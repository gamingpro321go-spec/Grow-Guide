"""Import species from a taxonomic authority into the catalogue.

Every row written here comes from an authority response. Nothing is
synthesised, inferred or padded: if the authority returns 400 species for a
family, the catalogue gains 400, and the import report says so. A target
figure is never a reason to invent a record.

Provenance
----------
Each run opens a :class:`~app.database.models.TaxonomyImport` row recording the
authority, dataset, version, licence, attribution and query, and closes it with
the real counts. Each species keeps its authority identifier in
``external_ids`` so it can be re-resolved later, plus the dataset and licence in
``extra``. A species whose origin cannot be stated is not useful to a reviewer.

Deduplication
-------------
Matching is on ``accepted_name_normalised`` (see
:func:`~app.taxonomy.gbif.normalise_scientific_name`) and on the authority key.
A re-import updates in place rather than inserting a second row, so running an
import twice is safe.

Verification status
-------------------
Imported species are recorded as ``MACHINE_EXTRACTED``, never as verified. The
backbone is authoritative for *nomenclature*, which is not the same as a human
having confirmed the record is correct and agriculturally relevant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    Species,
    SpeciesName,
    TaxonomicSynonym,
    TaxonomyImport,
    User,
    VerificationStatus,
)
from app.services import audit
from app.taxonomy.gbif import (
    AGRICULTURAL_TAXA,
    BACKBONE_ATTRIBUTION,
    BACKBONE_DATASET_KEY,
    BACKBONE_LICENCE,
    BACKBONE_LICENCE_URL,
    BACKBONE_TITLE,
    MAX_PAGE_SIZE,
    TAXA_GROUPS,
    GbifClient,
    GbifError,
    GbifTaxon,
    map_language,
    normalise_scientific_name,
)

#: Fetching vernacular names costs one request per species, so it is opt-in and
#: bounded. 40 families at 1000 species each would otherwise be 40,000 requests.
DEFAULT_VERNACULAR_LIMIT = 0


@dataclass
class ImportCounters:
    records_seen: int = 0
    species_created: int = 0
    species_updated: int = 0
    species_skipped: int = 0
    names_created: int = 0
    synonyms_created: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def total_species(self) -> int:
        return self.species_created + self.species_updated


@dataclass
class ImportResult:
    import_id: object
    counters: ImportCounters
    status: str
    families: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "import_id": str(self.import_id),
            "status": self.status,
            "records_seen": self.counters.records_seen,
            "species_created": self.counters.species_created,
            "species_updated": self.counters.species_updated,
            "species_skipped": self.counters.species_skipped,
            "names_created": self.counters.names_created,
            "synonyms_created": self.counters.synonyms_created,
            "errors": self.counters.errors[:20],
            "notes": self.counters.notes,
            "families": self.families,
        }


def resolve_families(
    *, families: list[str] | None = None, groups: list[str] | None = None
) -> dict[str, int]:
    """Turn family names and group names into verified backbone keys.

    Raises:
        ValueError: on a family or group that is not in the verified table. An
            unverified key would import the wrong taxon under a trusted name,
            so guessing is refused.
    """
    selected: dict[str, int] = {}
    for group in groups or []:
        if group not in TAXA_GROUPS:
            raise ValueError(
                f"Unknown taxa group {group!r}. Available: {sorted(TAXA_GROUPS)}"
            )
        for family in TAXA_GROUPS[group]:
            selected[family] = AGRICULTURAL_TAXA[family]
    for family in families or []:
        if family not in AGRICULTURAL_TAXA:
            raise ValueError(
                f"Family {family!r} has no verified GBIF key. Add it to "
                "AGRICULTURAL_TAXA only after resolving and checking the key "
                "against the API."
            )
        selected[family] = AGRICULTURAL_TAXA[family]
    if not selected and not families and not groups:
        selected = dict(AGRICULTURAL_TAXA)
    return selected


def import_species(
    db: Session,
    *,
    families: list[str] | None = None,
    groups: list[str] | None = None,
    species_names: list[str] | None = None,
    max_species: int | None = None,
    per_family_limit: int | None = None,
    vernacular_limit: int = DEFAULT_VERNACULAR_LIMIT,
    include_synonyms: bool = False,
    client: GbifClient | None = None,
    actor: audit.Actor | User | None = None,
    progress=None,
) -> ImportResult:
    """Import accepted species for the selected families.

    Args:
        species_names: Import these specific species by scientific name, in
            addition to any families or groups. Family selection takes an
            arbitrary slice of a large family -- the first 150 of the 14,546
            species in Poaceae contained neither rice nor wheat -- so the crops
            that matter have to be nameable. One match request per name.
        max_species: Stop after this many species in total.
        per_family_limit: Stop after this many species per family.
        vernacular_limit: Fetch vernacular names for the first N species of
            each family. Costs one request each, so it is bounded.
        include_synonyms: Also fetch and store synonyms. One request per
            species.
        progress: Optional ``callable(family, done, total)`` for a CLI meter.
    """
    requested_names = [n.strip() for n in (species_names or []) if n and n.strip()]
    if requested_names and not families and not groups:
        # resolve_families() treats "nothing selected" as "every verified
        # family", which is the right default for a bare import. It is the
        # wrong one here: asking for Oryza sativa by name must not also drag in
        # a slice of all 41 families.
        selected: dict[str, int] = {}
    else:
        selected = resolve_families(families=families, groups=groups)
    counters = ImportCounters()

    owned = client is None
    client = client or GbifClient()
    try:
        dataset = client.backbone_dataset()
    except GbifError:
        # Nothing has been written yet, so there is no import row to close.
        if owned:
            client.close()
        raise

    record = TaxonomyImport(
        authority="gbif",
        dataset_key=dataset["key"],
        dataset_title=dataset["title"] or BACKBONE_TITLE,
        dataset_version=dataset.get("version"),
        licence=BACKBONE_LICENCE,
        licence_url=dataset.get("licence") or BACKBONE_LICENCE_URL,
        attribution=dataset.get("citation") or BACKBONE_ATTRIBUTION,
        source_url=dataset.get("doi"),
        query={
            "families": sorted(selected),
            "groups": sorted(groups or []),
            "species_names": sorted(requested_names),
            "rank": "SPECIES",
            "status": "ACCEPTED",
            "max_species": max_species,
            "per_family_limit": per_family_limit,
            "vernacular_limit": vernacular_limit,
            "include_synonyms": include_synonyms,
        },
        started_at=datetime.now(UTC),
        status="running",
        triggered_by_id=(
            actor.user.id if isinstance(actor, audit.Actor) and actor.user else None
        ),
    )
    db.add(record)
    db.flush()

    per_family: dict[str, int] = {}
    # Initialised before the try so the finally block always has a real value
    # to record, even if the body raises before deciding one.
    status = "failed"
    try:
        if requested_names:
            # Before the families: a max_species ceiling must not starve the
            # specifically requested crops out behind a bulk family slice.
            _import_named_species(
                db,
                client=client,
                names=requested_names,
                dataset=dataset,
                counters=counters,
                vernacular_limit=vernacular_limit,
                include_synonyms=include_synonyms,
            )
            db.flush()

        for family, key in selected.items():
            if max_species is not None and counters.total_species >= max_species:
                counters.notes.append(
                    f"Stopped at the {max_species}-species ceiling before {family}."
                )
                break
            before = counters.total_species
            try:
                _import_family(
                    db,
                    client=client,
                    family=family,
                    key=key,
                    dataset=dataset,
                    counters=counters,
                    max_species=max_species,
                    per_family_limit=per_family_limit,
                    vernacular_limit=vernacular_limit,
                    include_synonyms=include_synonyms,
                    progress=progress,
                )
            except GbifError as exc:
                counters.errors.append(f"{family}: {exc}")
            per_family[family] = counters.total_species - before
            db.flush()

        status = "completed" if not counters.errors else "partial"
    except Exception as exc:  # pragma: no cover - defensive
        status = "failed"
        counters.errors.append(f"{type(exc).__name__}: {exc}")
        raise
    finally:
        record.finished_at = datetime.now(UTC)
        record.status = status
        record.records_seen = counters.records_seen
        record.species_created = counters.species_created
        record.species_updated = counters.species_updated
        record.species_skipped = counters.species_skipped
        record.names_created = counters.names_created
        record.synonyms_created = counters.synonyms_created
        record.error_count = len(counters.errors)
        record.errors = counters.errors[:200]
        record.notes = counters.notes
        db.flush()
        if owned:
            client.close()

    audit.record(
        db,
        action="taxonomy.imported",
        actor=actor,
        actor_default=audit.system_actor("taxonomy-importer"),
        entity_type="taxonomy_import",
        entity_id=record.id,
        summary=(
            f"Imported {counters.species_created} new and updated "
            f"{counters.species_updated} species from {record.dataset_title} "
            f"across {len(per_family)} families"
        ),
        payload={
            "authority": "gbif",
            "dataset": record.dataset_title,
            "dataset_version": record.dataset_version,
            "licence": record.licence,
            "families": per_family,
            "species_created": counters.species_created,
            "species_updated": counters.species_updated,
            "names_created": counters.names_created,
            "errors": len(counters.errors),
        },
        outcome="success" if status == "completed" else "failure",
    )

    return ImportResult(
        import_id=record.id, counters=counters, status=status, families=per_family
    )


def _import_named_species(
    db: Session,
    *,
    client: GbifClient,
    names: list[str],
    dataset: dict,
    counters: ImportCounters,
    vernacular_limit: int,
    include_synonyms: bool,
) -> None:
    """Import specific species by scientific name.

    Family selection cannot reach a named crop. ``per_family_limit`` keeps the
    first N species a family returns, and that order has nothing to do with
    agricultural importance: a 150-species slice of Poaceae arrived with
    neither rice, wheat, maize, sorghum nor sugarcane in it. A catalogue for
    Indian farming that lacks rice is not a catalogue, so the crops that matter
    are named rather than hoped for.

    Resolution goes through GBIF's own matcher rather than a guessed key, but
    the match is not taken on trust. ``/species/match`` fuzzy-matches by
    default, and this module exists to refuse importing the wrong taxon under a
    trusted name -- the same reason an unverified family key is refused. A
    match is written only when it is an accepted species, in one of the
    verified agricultural families, whose canonical name is the name that was
    asked for. Everything else is recorded as skipped, with the reason.
    """
    for raw in names:
        requested = raw.strip()
        if not requested:
            continue
        try:
            taxon = client.match_name(requested)
        except GbifError as exc:
            counters.errors.append(f"{requested}: {exc}")
            continue

        counters.records_seen += 1

        if taxon is None or not taxon.key:
            counters.species_skipped += 1
            counters.notes.append(f"{requested}: no match in the GBIF backbone")
            continue

        # A fuzzy match is a different organism with a similar name. Writing it
        # under the requested name is the exact error this guard prevents, so
        # compare what came back against what was asked for.
        if taxon.normalised_name != normalise_scientific_name(requested):
            counters.species_skipped += 1
            counters.notes.append(
                f"{requested}: refused, GBIF matched {taxon.scientific_name!r} "
                "instead -- name it exactly, or import its family"
            )
            continue

        if (taxon.rank or "").upper() != "SPECIES":
            counters.species_skipped += 1
            counters.notes.append(
                f"{requested}: refused, resolved to rank {taxon.rank!r} rather "
                "than a species"
            )
            continue

        if not taxon.is_accepted:
            counters.species_skipped += 1
            counters.notes.append(
                f"{requested}: refused, status {taxon.taxonomic_status!r} rather "
                "than an accepted name; synonyms belong against their accepted "
                "species, not as catalogue entries"
            )
            continue

        family = taxon.family
        if not family or family not in AGRICULTURAL_TAXA:
            counters.species_skipped += 1
            counters.notes.append(
                f"{requested}: refused, family {family!r} is outside the "
                "verified agricultural families"
            )
            continue

        species, created = _upsert_species(db, taxon, dataset, family)
        if created:
            counters.species_created += 1
            # Vernacular names reference species_id, so the row must exist.
            db.flush()
        else:
            counters.species_updated += 1

        if vernacular_limit:
            counters.names_created += _import_vernacular_names(
                db, client=client, species=species, taxon=taxon, counters=counters
            )
        if include_synonyms:
            counters.synonyms_created += _import_synonyms(
                db, client=client, species=species, taxon=taxon, counters=counters
            )
        db.commit()

    counters.notes.append(f"named species: {len(names)} requested")


def _import_family(
    db: Session,
    *,
    client: GbifClient,
    family: str,
    key: int,
    dataset: dict,
    counters: ImportCounters,
    max_species: int | None,
    per_family_limit: int | None,
    vernacular_limit: int,
    include_synonyms: bool,
    progress,
) -> None:
    """Page through one family, writing species as they arrive."""
    offset = 0
    imported_here = 0
    total = client.count_species(higher_taxon_key=key)

    while True:
        if per_family_limit is not None and imported_here >= per_family_limit:
            break
        if max_species is not None and counters.total_species >= max_species:
            break

        remaining_family = (
            per_family_limit - imported_here if per_family_limit is not None else MAX_PAGE_SIZE
        )
        remaining_total = (
            max_species - counters.total_species if max_species is not None else MAX_PAGE_SIZE
        )
        page_size = max(1, min(MAX_PAGE_SIZE, remaining_family, remaining_total))

        page = client.search_species(
            higher_taxon_key=key, limit=page_size, offset=offset
        )
        if not page.taxa:
            break

        usable = [
            taxon
            for taxon in page.taxa
            # Synonyms are stored against their accepted name, not as catalogue
            # entries of their own.
            if taxon.key and taxon.scientific_name and taxon.is_accepted
        ]
        counters.records_seen += len(page.taxa)
        counters.species_skipped += len(page.taxa) - len(usable)

        # One pair of queries for the whole page. Resolving each species with
        # its own SELECT costs a network round trip per record, which over a
        # pooled connection to a remote region dominates the entire import --
        # a 14,000-species family took hours rather than minutes.
        existing = _existing_species(db, usable)

        for taxon in usable:
            species, created = _upsert_species(
                db, taxon, dataset, family, existing=existing
            )
            if created:
                counters.species_created += 1
            else:
                counters.species_updated += 1
            imported_here += 1

            wants_children = include_synonyms or (
                vernacular_limit and imported_here <= vernacular_limit
            )
            if wants_children and created:
                # Names and synonyms are keyed by species_id, so the row has to
                # exist before they can reference it. Flushed only for records
                # that actually get children -- flushing every species is what
                # made the bulk path slow in the first place.
                db.flush()

            if vernacular_limit and imported_here <= vernacular_limit:
                counters.names_created += _import_vernacular_names(
                    db, client=client, species=species, taxon=taxon, counters=counters
                )
            if include_synonyms:
                counters.synonyms_created += _import_synonyms(
                    db, client=client, species=species, taxon=taxon, counters=counters
                )

        # Commit per page rather than once at the end. A multi-hour import held
        # in a single transaction loses everything to one dropped connection,
        # and re-running it then starts from zero.
        db.commit()
        if progress is not None:
            progress(family, imported_here, total)

        offset += page.limit or page_size
        if page.end_of_records:
            break

    counters.notes.append(f"{family}: imported {imported_here} of {total} available")


def _existing_species(db: Session, taxa: list[GbifTaxon]) -> dict[str, Species]:
    """Resolve which of these taxa the catalogue already holds.

    Returns a lookup keyed by ``gbif:<key>`` and by normalised accepted name,
    so ``_upsert_species`` needs no query of its own. Both keys are populated
    because a record imported from another authority has no GBIF key yet and is
    matched by name instead.
    """
    if not taxa:
        return {}

    keys = [str(taxon.key) for taxon in taxa]
    names = [taxon.normalised_name for taxon in taxa]
    found: dict[str, Species] = {}

    # The JSON-path comparison is PostgreSQL-only; on SQLite the name lookup
    # below carries the whole job, which is correct but matches by name alone.
    if db.bind.dialect.name == "postgresql":
        for species in db.scalars(
            select(Species).where(Species.external_ids["gbif"].as_string().in_(keys))
        ):
            gbif_key = (species.external_ids or {}).get("gbif")
            if gbif_key:
                found[f"gbif:{gbif_key}"] = species

    for species in db.scalars(
        select(Species).where(Species.accepted_name_normalised.in_(names))
    ):
        if species.accepted_name_normalised:
            found.setdefault(species.accepted_name_normalised, species)

    return found


def _upsert_species(
    db: Session,
    taxon: GbifTaxon,
    dataset: dict,
    family: str,
    *,
    existing: dict[str, Species] | None = None,
) -> tuple[Species, bool]:
    """Insert or update one species. Returns ``(species, created)``.

    ``existing`` is the page-wide lookup from :func:`_existing_species`. When it
    is omitted the lookup is done for this record alone -- correct, but one
    round trip per species, so callers importing in bulk should pass it.
    """
    normalised = taxon.normalised_name
    gbif_key = str(taxon.key)

    if existing is None:
        existing = _existing_species(db, [taxon])

    # Match on the authority key first -- it is exact -- then on the normalised
    # name, which catches a record imported earlier from another authority.
    species = existing.get(f"gbif:{gbif_key}")
    if species is None:
        candidate = existing.get(normalised)
        if candidate is not None and (candidate.external_ids or {}).get("gbif") in (
            None,
            gbif_key,
        ):
            species = candidate

    created = species is None
    if species is None:
        species = Species(scientific_name=taxon.scientific_name)
        db.add(species)
        # Register it so a second taxon on the same page that normalises to the
        # same name updates this record instead of inserting a duplicate.
        existing[f"gbif:{gbif_key}"] = species
        existing.setdefault(normalised, species)

    species.scientific_name = taxon.scientific_name
    species.accepted_name = taxon.canonical_name or taxon.scientific_name
    species.accepted_name_normalised = normalised
    species.authorship = taxon.authorship
    species.rank = (taxon.rank or "SPECIES").lower()
    species.kingdom = taxon.kingdom
    species.phylum = taxon.phylum
    species.class_name = taxon.class_name
    species.order_name = taxon.order_name
    species.family = taxon.family or family
    species.genus = taxon.genus
    species.specific_epithet = _epithet(taxon)
    species.external_ids = {**(species.external_ids or {}), "gbif": gbif_key}
    # Authoritative for nomenclature is NOT the same as human-verified.
    species.verification_status = VerificationStatus.MACHINE_EXTRACTED
    species.domains = sorted(
        set(species.domains or []) | set(_domains_for(taxon, family))
    )
    species.extra = {
        **(species.extra or {}),
        "import": {
            "authority": "gbif",
            "dataset_key": dataset.get("key", BACKBONE_DATASET_KEY),
            "dataset_title": dataset.get("title", BACKBONE_TITLE),
            "dataset_version": dataset.get("version"),
            "licence": BACKBONE_LICENCE,
            "attribution": dataset.get("citation") or BACKBONE_ATTRIBUTION,
            "imported_at": datetime.now(UTC).isoformat(),
            "source_family": family,
        },
    }
    return species, created


def _epithet(taxon: GbifTaxon) -> str | None:
    """The specific epithet, from the canonical binomial."""
    name = taxon.canonical_name or taxon.species or ""
    parts = name.split()
    return parts[1] if len(parts) >= 2 else None


# Which agricultural domains a family belongs to. Used by the catalogue filters
# and by package selection; derived from the family, never from the species.
_FAMILY_DOMAINS: dict[str, tuple[str, ...]] = {
    "Poaceae": ("crop", "cereal", "fodder"),
    "Fabaceae": ("crop", "pulse", "fodder"),
    "Solanaceae": ("crop", "vegetable"),
    "Cucurbitaceae": ("crop", "vegetable"),
    "Brassicaceae": ("crop", "vegetable", "oilseed"),
    "Amaranthaceae": ("crop", "vegetable"),
    "Convolvulaceae": ("crop", "tuber"),
    "Dioscoreaceae": ("crop", "tuber"),
    "Apiaceae": ("crop", "vegetable", "spice"),
    "Arecaceae": ("crop", "plantation", "tree"),
    "Musaceae": ("crop", "fruit"),
    "Rutaceae": ("crop", "fruit", "tree"),
    "Anacardiaceae": ("crop", "fruit", "tree"),
    "Myrtaceae": ("crop", "fruit", "tree", "forestry"),
    "Rosaceae": ("crop", "fruit", "tree"),
    "Vitaceae": ("crop", "fruit"),
    "Moraceae": ("crop", "fruit", "tree"),
    "Caricaceae": ("crop", "fruit"),
    "Bromeliaceae": ("crop", "fruit"),
    "Oxalidaceae": ("crop", "fruit"),
    "Sapindaceae": ("crop", "fruit", "tree"),
    "Lythraceae": ("crop", "fruit"),
    "Zingiberaceae": ("crop", "spice", "medicinal"),
    "Piperaceae": ("crop", "spice"),
    "Malvaceae": ("crop", "fibre", "vegetable"),
    "Euphorbiaceae": ("crop", "tuber", "industrial"),
    "Lamiaceae": ("crop", "medicinal", "spice"),
    "Asteraceae": ("crop", "oilseed", "vegetable"),
    "Linaceae": ("crop", "oilseed", "fibre"),
    "Pedaliaceae": ("crop", "oilseed"),
    "Bovidae": ("livestock",),
    "Suidae": ("livestock",),
    "Phasianidae": ("poultry",),
    "Anatidae": ("poultry",),
    "Cichlidae": ("fisheries",),
    "Apidae": ("apiculture", "pollinator"),
    "Bombycidae": ("sericulture",),
    "Noctuidae": ("pest",),
    "Pyralidae": ("pest",),
    "Aphididae": ("pest",),
    "Tephritidae": ("pest",),
}


def _domains_for(taxon: GbifTaxon, family: str) -> tuple[str, ...]:
    return _FAMILY_DOMAINS.get(taxon.family or family, ())


def _import_vernacular_names(
    db: Session,
    *,
    client: GbifClient,
    species: Species,
    taxon: GbifTaxon,
    counters: ImportCounters,
) -> int:
    """Store vernacular names, skipping any already present."""
    try:
        names = client.vernacular_names(taxon.key)
    except GbifError as exc:
        counters.errors.append(f"{taxon.scientific_name} vernacular names: {exc}")
        return 0

    existing = {
        (row.language_code, row.name.casefold())
        for row in db.scalars(
            select(SpeciesName).where(SpeciesName.species_id == species.id)
        )
    }
    written = 0
    for entry in names:
        # The client already filters by language, but the check is repeated here
        # because this is the layer that writes the row: language_code drives
        # the language endpoint and the size of every offline package, and an
        # unmapped code would be stored verbatim.
        language = map_language(entry.language)
        if language is None:
            continue

        fingerprint = (language, entry.name.casefold())
        if fingerprint in existing:
            continue
        existing.add(fingerprint)
        db.add(
            SpeciesName(
                species_id=species.id,
                language_code=language,
                name=entry.name,
                name_type="common",
                region=entry.country,
                is_preferred=entry.preferred,
            )
        )
        written += 1
    if written:
        db.flush()
    return written


def _import_synonyms(
    db: Session,
    *,
    client: GbifClient,
    species: Species,
    taxon: GbifTaxon,
    counters: ImportCounters,
) -> int:
    try:
        synonyms = client.synonyms(taxon.key)
    except GbifError as exc:
        counters.errors.append(f"{taxon.scientific_name} synonyms: {exc}")
        return 0

    existing = {
        row.synonym_name_normalised
        for row in db.scalars(
            select(TaxonomicSynonym).where(TaxonomicSynonym.species_id == species.id)
        )
    }
    written = 0
    for synonym in synonyms:
        normalised = normalise_scientific_name(
            synonym.canonical_name or synonym.scientific_name
        )
        if not normalised or normalised in existing:
            continue
        existing.add(normalised)
        db.add(
            TaxonomicSynonym(
                species_id=species.id,
                synonym_name=synonym.scientific_name[:300],
                synonym_name_normalised=normalised[:300],
                authorship=synonym.authorship,
                synonym_type=(synonym.taxonomic_status or "synonym").lower(),
                authority="gbif",
            )
        )
        written += 1
    if written:
        db.flush()
    return written


# --- reporting -------------------------------------------------------------


def catalogue_statistics(db: Session) -> dict:
    """Real counts for the Taxonomy dashboard. No estimates."""
    total = db.scalar(select(func.count()).select_from(Species)) or 0
    by_kingdom = {
        str(row[0] or "unknown"): row[1]
        for row in db.execute(
            select(Species.kingdom, func.count()).group_by(Species.kingdom)
        ).all()
    }
    by_family = {
        str(row[0] or "unknown"): row[1]
        for row in db.execute(
            select(Species.family, func.count())
            .group_by(Species.family)
            .order_by(func.count().desc())
            .limit(50)
        ).all()
    }
    by_status = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(Species.verification_status, func.count()).group_by(
                Species.verification_status
            )
        ).all()
    }
    names_by_language = {
        str(row[0]): row[1]
        for row in db.execute(
            select(SpeciesName.language_code, func.count()).group_by(
                SpeciesName.language_code
            )
        ).all()
    }
    imports = [
        {
            "id": str(row.id),
            "authority": row.authority,
            "dataset": row.dataset_title,
            "version": row.dataset_version,
            "licence": row.licence,
            "attribution": row.attribution,
            "status": row.status,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "species_created": row.species_created,
            "species_updated": row.species_updated,
            "names_created": row.names_created,
            "errors": row.error_count,
        }
        for row in db.scalars(
            select(TaxonomyImport).order_by(TaxonomyImport.started_at.desc()).limit(10)
        )
    ]
    return {
        "species_total": total,
        "by_kingdom": by_kingdom,
        "by_family": by_family,
        "by_verification_status": by_status,
        "vernacular_names_total": db.scalar(
            select(func.count()).select_from(SpeciesName)
        )
        or 0,
        "vernacular_names_by_language": names_by_language,
        "synonyms_total": db.scalar(select(func.count()).select_from(TaxonomicSynonym))
        or 0,
        "imports": imports,
    }


__all__ = [
    "DEFAULT_VERNACULAR_LIMIT",
    "ImportCounters",
    "ImportResult",
    "catalogue_statistics",
    "import_species",
    "resolve_families",
]
