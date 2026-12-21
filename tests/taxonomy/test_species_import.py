"""The GBIF species importer.

Run entirely against a fake client. The real API is exercised separately by
``python -m app.cli verify-taxa``; a unit suite that needs the network is a
suite that gets skipped.

The behaviour these tests protect is mostly refusal: refusing to guess a family
key, refusing to store a synonym as a catalogue entry, and refusing to mark
imported nomenclature as verified. Each of those, if it broke, would produce
plausible-looking records rather than an error.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Species, SpeciesName, TaxonomicSynonym, VerificationStatus
from app.taxonomy.gbif import (
    AGRICULTURAL_TAXA,
    TAXA_GROUPS,
    GbifPage,
    GbifTaxon,
    GbifVernacularName,
    map_language,
    normalise_scientific_name,
)
from app.taxonomy.importer import (
    catalogue_statistics,
    import_species,
    resolve_families,
)


def taxon(
    key: int,
    name: str,
    *,
    status: str = "ACCEPTED",
    family: str = "Musaceae",
    genus: str = "Musa",
    canonical: str | None = None,
    authorship: str | None = None,
    rank: str = "SPECIES",
) -> GbifTaxon:
    return GbifTaxon(
        key=key,
        scientific_name=name,
        canonical_name=canonical or " ".join(name.split()[:2]),
        authorship=authorship,
        rank=rank,
        taxonomic_status=status,
        kingdom="Plantae",
        family=family,
        genus=genus,
    )


class FakeClient:
    """A GBIF stand-in that records what was asked of it.

    Request counts are asserted directly: vernacular lookups cost one request
    per species, and a regression that removed the bound would quietly turn a
    bulk import into tens of thousands of extra calls against a public API.
    """

    def __init__(
        self,
        pages: dict[int, list[list[GbifTaxon]]],
        *,
        vernacular: dict[int, list[GbifVernacularName]] | None = None,
        synonyms: dict[int, list[GbifTaxon]] | None = None,
        matches: dict[str, GbifTaxon | None] | None = None,
    ) -> None:
        self._pages = pages
        self._vernacular = vernacular or {}
        self._synonyms = synonyms or {}
        self._matches = matches or {}
        self.vernacular_calls: list[int] = []
        self.synonym_calls: list[int] = []
        self.match_calls: list[str] = []
        self.closed = False

    def match_name(self, name: str) -> GbifTaxon | None:
        self.match_calls.append(name)
        return self._matches.get(name)

    def backbone_dataset(self) -> dict:
        return {
            "key": "d7dddbf4-2cf0-4f39-9b2a-bb099caae36c",
            "title": "GBIF Backbone Taxonomy",
            "version": "2026-01-01",
            "citation": "GBIF Secretariat (2026)",
        }

    def count_species(self, *, higher_taxon_key: int, status: str = "ACCEPTED") -> int:
        return sum(len(page) for page in self._pages.get(higher_taxon_key, []))

    def search_species(
        self, *, higher_taxon_key: int, limit: int = 100, offset: int = 0
    ) -> GbifPage:
        flat = [t for page in self._pages.get(higher_taxon_key, []) for t in page]
        window = flat[offset : offset + limit]
        return GbifPage(
            taxa=window,
            offset=offset,
            limit=len(window) or limit,
            end_of_records=offset + limit >= len(flat),
            total=len(flat),
        )

    def vernacular_names(self, key: int, *, limit: int = 200):
        self.vernacular_calls.append(key)
        return self._vernacular.get(key, [])

    def synonyms(self, key: int, *, limit: int = 100):
        self.synonym_calls.append(key)
        return self._synonyms.get(key, [])

    def close(self) -> None:
        self.closed = True


MUSACEAE = AGRICULTURAL_TAXA["Musaceae"]


@pytest.fixture
def banana_client() -> FakeClient:
    return FakeClient(
        {
            MUSACEAE: [
                [
                    taxon(2, "Musa acuminata Colla", authorship="Colla"),
                    taxon(3, "Musa balbisiana Colla", authorship="Colla"),
                ]
            ]
        },
        vernacular={
            2: [
                GbifVernacularName(name="Banana", language="en", preferred=True),
                GbifVernacularName(name="வாழை", language="ta"),
                GbifVernacularName(name="Banaani", language="fi"),
            ]
        },
        synonyms={2: [taxon(99, "Musa chinensis Sweet", status="SYNONYM")]},
    )


class TestFamilyResolution:
    def test_an_undeclared_family_is_refused(self) -> None:
        """Guessing a key would import the wrong taxon under a trusted name."""
        with pytest.raises(ValueError, match="no verified GBIF key"):
            resolve_families(families=["Nonexistentaceae"])

    def test_an_unknown_group_is_refused(self) -> None:
        with pytest.raises(ValueError, match="Unknown taxa group"):
            resolve_families(groups=["invertebrates"])

    def test_a_group_expands_to_its_families(self) -> None:
        resolved = resolve_families(groups=["cereals_and_pulses"])
        assert set(resolved) == {"Poaceae", "Fabaceae"}
        assert resolved["Poaceae"] == AGRICULTURAL_TAXA["Poaceae"]

    def test_no_selection_means_every_declared_family(self) -> None:
        assert resolve_families() == AGRICULTURAL_TAXA

    def test_every_grouped_family_is_declared(self) -> None:
        """A group naming a family with no key would fail only at import time."""
        for group, families in TAXA_GROUPS.items():
            for family in families:
                assert family in AGRICULTURAL_TAXA, f"{group} names undeclared {family}"


class TestImport:
    def test_species_are_created_with_their_classification(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        result = import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=0
        )
        db.commit()
        assert result.counters.species_created == 2
        species = db.scalar(
            select(Species).where(Species.scientific_name == "Musa acuminata Colla")
        )
        assert species.family == "Musaceae"
        assert species.genus == "Musa"
        assert species.specific_epithet == "acuminata"
        assert species.authorship == "Colla"

    def test_provenance_is_recorded_on_every_record(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """A species whose origin cannot be stated is not trustworthy."""
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        db.commit()
        provenance = db.scalar(select(Species)).extra["import"]
        assert provenance["authority"] == "gbif"
        assert provenance["licence"].startswith("CC0")
        assert provenance["attribution"] == "GBIF Secretariat (2026)"
        assert provenance["dataset_version"] == "2026-01-01"
        assert provenance["imported_at"]

    def test_imported_species_are_never_marked_verified(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """GBIF settles the name. It does not review agricultural guidance."""
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        db.commit()
        statuses = {s.verification_status for s in db.scalars(select(Species))}
        assert statuses == {VerificationStatus.MACHINE_EXTRACTED}

    def test_a_synonym_is_not_stored_as_a_catalogue_entry(self, db: Session) -> None:
        """Otherwise the catalogue lists the same organism under two names."""
        client = FakeClient(
            {
                MUSACEAE: [
                    [
                        taxon(2, "Musa acuminata Colla"),
                        taxon(99, "Musa chinensis Sweet", status="SYNONYM"),
                    ]
                ]
            }
        )
        result = import_species(
            db, families=["Musaceae"], client=client, vernacular_limit=0
        )
        db.commit()
        assert result.counters.species_created == 1
        assert result.counters.species_skipped == 1
        names = {s.scientific_name for s in db.scalars(select(Species))}
        assert names == {"Musa acuminata Colla"}

    def test_a_record_with_no_key_is_skipped(self, db: Session) -> None:
        client = FakeClient({MUSACEAE: [[GbifTaxon(key=0, scientific_name="")]]})
        result = import_species(
            db, families=["Musaceae"], client=client, vernacular_limit=0
        )
        db.commit()
        assert result.counters.species_created == 0
        assert result.counters.species_skipped == 1

    def test_reimporting_updates_rather_than_duplicates(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        db.commit()
        again = import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=0
        )
        db.commit()
        assert again.counters.species_created == 0
        assert again.counters.species_updated == 2
        assert db.scalar(select(Species).where(Species.genus == "Musa")) is not None
        assert len(list(db.scalars(select(Species)))) == 2

    def test_two_records_normalising_alike_collapse_to_one(self, db: Session) -> None:
        """The page-wide lookup must register newly inserted records too.

        Resolving existence once per page is what makes the import fast. If a
        record created earlier in the same page were not registered in that
        lookup, the second spelling would insert a duplicate.
        """
        client = FakeClient(
            {
                MUSACEAE: [
                    [
                        taxon(2, "Musa acuminata Colla", authorship="Colla"),
                        taxon(2, "Musa  acuminata  (Colla)", authorship="(Colla)"),
                    ]
                ]
            }
        )
        import_species(db, families=["Musaceae"], client=client, vernacular_limit=0)
        db.commit()
        assert len(list(db.scalars(select(Species)))) == 1

    def test_max_species_is_honoured(self, db: Session) -> None:
        client = FakeClient(
            {MUSACEAE: [[taxon(i, f"Musa test{i}") for i in range(2, 12)]]}
        )
        result = import_species(
            db, families=["Musaceae"], client=client, max_species=4, vernacular_limit=0
        )
        db.commit()
        assert result.counters.total_species == 4

    def test_the_client_it_was_given_is_not_closed(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """A caller-supplied client belongs to the caller."""
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        assert banana_client.closed is False


class TestVernacularNames:
    def test_indian_language_names_are_stored(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=200
        )
        db.commit()
        stored = {
            name.language_code: name.name for name in db.scalars(select(SpeciesName))
        }
        assert stored["ta"] == "வாழை"
        assert stored["en"] == "Banana"

    def test_languages_the_platform_does_not_serve_are_dropped(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """Storing every GBIF language would inflate every offline package."""
        import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=200
        )
        db.commit()
        assert "fi" not in {n.language_code for n in db.scalars(select(SpeciesName))}

    def test_the_vernacular_limit_bounds_the_request_count(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """One request per species, so the bound is what keeps an import sane."""
        import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=1
        )
        db.commit()
        assert len(banana_client.vernacular_calls) == 1

    def test_zero_means_no_vernacular_requests_at_all(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        assert banana_client.vernacular_calls == []


class TestSynonyms:
    def test_synonyms_are_not_fetched_unless_asked_for(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        assert banana_client.synonym_calls == []

    def test_synonyms_are_attached_to_the_accepted_species(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(
            db,
            families=["Musaceae"],
            client=banana_client,
            vernacular_limit=0,
            include_synonyms=True,
        )
        db.commit()
        synonym = db.scalar(select(TaxonomicSynonym))
        assert synonym.synonym_name == "Musa chinensis Sweet"
        accepted = db.get(Species, synonym.species_id)
        assert accepted.scientific_name == "Musa acuminata Colla"


class TestStatistics:
    def test_counts_are_real_and_not_estimated(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        import_species(
            db, families=["Musaceae"], client=banana_client, vernacular_limit=200
        )
        db.commit()
        stats = catalogue_statistics(db)
        assert stats["species_total"] == 2
        assert stats["by_family"]["Musaceae"] == 2
        assert stats["vernacular_names_by_language"]["ta"] == 1

    def test_an_empty_catalogue_reports_zero(self, db: Session) -> None:
        stats = catalogue_statistics(db)
        assert stats["species_total"] == 0
        assert stats["imports"] == []

    def test_the_import_run_itself_is_recorded(
        self, db: Session, banana_client: FakeClient
    ) -> None:
        """An import with no audit row cannot be traced back to its dataset."""
        import_species(db, families=["Musaceae"], client=banana_client, vernacular_limit=0)
        db.commit()
        runs = catalogue_statistics(db)["imports"]
        assert len(runs) == 1
        assert runs[0]["status"] == "completed"
        assert runs[0]["species_created"] == 2


class TestNameNormalisation:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Musa acuminata Colla", "musa acuminata"),
            ("Oryza sativa L.", "oryza sativa"),
            ("Mangifera indica (Burm.f.) Merr.", "mangifera indica"),
            ("Cocos  nucifera", "cocos nucifera"),
            ("ORYZA SATIVA", "oryza sativa"),
            # Infraspecific markers are lower case and must survive.
            ("Brassica oleracea var. capitata", "brassica oleracea var. capitata"),
            ("Oryza sativa subsp. indica", "oryza sativa subsp. indica"),
        ],
    )
    def test_spellings_of_one_organism_collapse(self, raw: str, expected: str) -> None:
        assert normalise_scientific_name(raw) == expected

    def test_an_empty_name_normalises_to_empty(self) -> None:
        assert normalise_scientific_name(None) == ""
        assert normalise_scientific_name("") == ""

    def test_different_organisms_do_not_collapse(self) -> None:
        assert normalise_scientific_name("Musa acuminata") != normalise_scientific_name(
            "Musa balbisiana"
        )


class TestLanguageMapping:
    @pytest.mark.parametrize(
        ("gbif_code", "stored"),
        [("tam", "ta"), ("hin", "hi"), ("eng", "en"), ("ta", "ta")],
    )
    def test_iso_639_3_maps_to_the_stored_code(
        self, gbif_code: str, stored: str
    ) -> None:
        assert map_language(gbif_code) == stored

    @pytest.mark.parametrize("code", ["fin", "deu", "", None, "zzz"])
    def test_a_language_the_platform_does_not_serve_is_dropped(self, code) -> None:
        assert map_language(code) is None


class TestNamedSpeciesImport:
    """Importing specific crops by name.

    This path exists because a family slice cannot reach a named crop: the
    first 150 species of the 14,546 in Poaceae arrived in production with
    neither rice nor wheat in them, which made the catalogue useless for the
    crops Indian farming actually runs on.

    Most of what follows is refusal. GBIF's matcher fuzzy-matches by default,
    so an unguarded lookup would file a different organism under the requested
    name -- the same failure the verified-family table exists to prevent, only
    harder to notice, because the record looks entirely plausible.
    """

    def test_imports_a_named_species_with_no_family_selected(
        self, db: Session
    ) -> None:
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        client = FakeClient({}, matches={"Oryza sativa": rice})

        result = import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=0
        )

        assert result.counters.species_created == 1
        stored = db.scalars(select(Species)).all()
        assert [sp.accepted_name for sp in stored] == ["Oryza sativa"]
        assert stored[0].family == "Poaceae"

    def test_imported_species_is_not_marked_verified(self, db: Session) -> None:
        # Nomenclature from an automated import is machine-extracted, however
        # authoritative the source: a human has still not checked it.
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        client = FakeClient({}, matches={"Oryza sativa": rice})

        import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=0
        )

        stored = db.scalars(select(Species)).one()
        assert stored.verification_status == VerificationStatus.MACHINE_EXTRACTED

    def test_fuzzy_match_to_a_different_organism_is_refused(
        self, db: Session
    ) -> None:
        # The important one. GBIF answers a misspelling with its best guess, and
        # storing that under the requested name files the wrong organism as a
        # crop. Nothing downstream could detect it.
        wrong = taxon(1, "Oryza rufipogon Griff.", family="Poaceae", genus="Oryza")
        client = FakeClient({}, matches={"Oryza sative": wrong})

        result = import_species(
            db, species_names=["Oryza sative"], client=client, vernacular_limit=0
        )

        assert result.counters.species_created == 0
        assert result.counters.species_skipped == 1
        assert not db.scalars(select(Species)).all()
        assert any("refused" in note and "rufipogon" in note for note in result.counters.notes)

    def test_higher_rank_match_is_refused(self, db: Session) -> None:
        # A genus-level match would enter the catalogue as though it were a
        # species, and every claim later attached to it would be mis-scoped.
        genus_hit = taxon(
            2, "Oryza", family="Poaceae", genus="Oryza", canonical="Oryza", rank="GENUS"
        )
        client = FakeClient({}, matches={"Oryza": genus_hit})

        result = import_species(
            db, species_names=["Oryza"], client=client, vernacular_limit=0
        )

        assert result.counters.species_created == 0
        assert any("rank" in note for note in result.counters.notes)

    def test_synonym_is_refused_as_a_catalogue_entry(self, db: Session) -> None:
        syn = taxon(
            3, "Oryza latifolia Desv.", status="SYNONYM", family="Poaceae", genus="Oryza"
        )
        client = FakeClient({}, matches={"Oryza latifolia": syn})

        result = import_species(
            db, species_names=["Oryza latifolia"], client=client, vernacular_limit=0
        )

        assert result.counters.species_created == 0
        assert not db.scalars(select(Species)).all()

    def test_species_outside_the_verified_families_is_refused(
        self, db: Session
    ) -> None:
        # Keeps the catalogue inside the agricultural scope the family table
        # defines, rather than letting any organism in through a name.
        offpiste = taxon(4, "Panthera tigris L.", family="Felidae", genus="Panthera")
        client = FakeClient({}, matches={"Panthera tigris": offpiste})

        result = import_species(
            db, species_names=["Panthera tigris"], client=client, vernacular_limit=0
        )

        assert result.counters.species_created == 0
        assert any("outside the verified" in note for note in result.counters.notes)

    def test_unmatched_name_is_recorded_not_silently_dropped(
        self, db: Session
    ) -> None:
        client = FakeClient({}, matches={})

        result = import_species(
            db, species_names=["Nonexistent planta"], client=client, vernacular_limit=0
        )

        assert result.counters.species_skipped == 1
        assert any("no match" in note for note in result.counters.notes)

    def test_vernacular_names_are_fetched_for_named_species(
        self, db: Session
    ) -> None:
        # The bilingual requirement rides on these: a Tamil crop name reaches
        # the catalogue only if the vernacular lookup runs on this path too.
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        client = FakeClient(
            {},
            matches={"Oryza sativa": rice},
            vernacular={
                2703465: [
                    GbifVernacularName(name="Rice", language="eng"),
                    GbifVernacularName(name="நெல்", language="tam"),
                ]
            },
        )

        result = import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=5
        )

        assert result.counters.names_created == 2
        assert client.vernacular_calls == [2703465]
        stored = db.scalars(select(SpeciesName)).all()
        tamil = [n for n in stored if n.language_code == map_language("tam")]
        # The Tamil word must survive intact, combining marks and all.
        assert tamil and tamil[0].name == "நெல்"

    def test_rerunning_a_named_import_updates_rather_than_duplicates(
        self, db: Session
    ) -> None:
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        client = FakeClient({}, matches={"Oryza sativa": rice})

        import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=0
        )
        again = import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=0
        )

        assert again.counters.species_created == 0
        assert again.counters.species_updated == 1
        assert len(db.scalars(select(Species)).all()) == 1

    def test_a_species_only_request_does_not_also_import_every_family(
        self, db: Session
    ) -> None:
        # resolve_families() treats an empty selection as every verified
        # family, which is correct for a bare import and wrong here: naming one
        # crop must not quietly pull in a slice of all 41 families.
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        bananas = [taxon(100 + i, f"Musa test{i}") for i in range(3)]
        client = FakeClient({MUSACEAE: [bananas]}, matches={"Oryza sativa": rice})

        import_species(
            db, species_names=["Oryza sativa"], client=client, vernacular_limit=0
        )

        names = {sp.accepted_name for sp in db.scalars(select(Species)).all()}
        assert names == {"Oryza sativa"}

    def test_named_species_run_before_a_family_ceiling_can_exhaust_the_budget(
        self, db: Session
    ) -> None:
        # A max_species ceiling must not starve the specifically requested crop
        # behind a bulk family slice that happens to be listed first.
        rice = taxon(2703465, "Oryza sativa L.", family="Poaceae", genus="Oryza")
        bananas = [taxon(100 + i, f"Musa test{i}") for i in range(5)]
        client = FakeClient(
            {MUSACEAE: [bananas]}, matches={"Oryza sativa": rice}
        )

        import_species(
            db,
            families=["Musaceae"],
            species_names=["Oryza sativa"],
            max_species=1,
            client=client,
            vernacular_limit=0,
        )

        names = {sp.accepted_name for sp in db.scalars(select(Species)).all()}
        assert "Oryza sativa" in names
