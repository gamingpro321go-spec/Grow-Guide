"""Species catalogue and taxonomy import endpoints.

The GBIF client (``app.taxonomy.gbif``) and the importer
(``app.taxonomy.importer``) are already implemented and tested; this router is
the administrative surface over them.

Provenance is not optional here. Every import writes a ``taxonomy_imports``
row recording the authority, dataset, version, licence, attribution and the
real counts, and the catalogue endpoints report verification status so
imported-but-unreviewed records are never presented as verified.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CatalogueStatisticsResponse,
    SpeciesDetail,
    SpeciesImportRequest,
    SpeciesImportResult,
    SpeciesListResponse,
    SpeciesRead,
    TaxonomyImportRead,
    TaxonomySourceReference,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_collector,
)
from app.database.models import (
    Species,
    SpeciesName,
    TaxonomicSynonym,
    TaxonomyImport,
    User,
    VerificationStatus,
)
from app.database.session import get_db
from app.services import audit
from app.taxonomy.gbif import (
    AGRICULTURAL_TAXA,
    BACKBONE_ATTRIBUTION,
    BACKBONE_DOI,
    BACKBONE_LICENCE,
    BACKBONE_LICENCE_URL,
    BACKBONE_TITLE,
    TAXA_GROUPS,
    GbifError,
)
from app.taxonomy.importer import catalogue_statistics, import_species, resolve_families

router = APIRouter(prefix="/taxonomy", tags=["taxonomy"])


def _to_species_read(db: Session, species: Species) -> SpeciesRead:
    read = SpeciesRead.model_validate(species)
    read.name_count = (
        db.scalar(
            select(func.count())
            .select_from(SpeciesName)
            .where(SpeciesName.species_id == species.id)
        )
        or 0
    )
    read.synonym_count = (
        db.scalar(
            select(func.count())
            .select_from(TaxonomicSynonym)
            .where(TaxonomicSynonym.species_id == species.id)
        )
        or 0
    )
    return read


@router.get("/species", response_model=SpeciesListResponse)
def list_species(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    search: str | None = Query(
        default=None, max_length=300, description="Scientific or vernacular name"
    ),
    family: str | None = Query(default=None, max_length=100),
    genus: str | None = Query(default=None, max_length=100),
    kingdom: str | None = Query(default=None, max_length=100),
    domain: str | None = Query(
        default=None, max_length=40, description="Domain tag, e.g. crop, pest, medicinal"
    ),
    verification_status: VerificationStatus | None = Query(default=None),
    rank: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> SpeciesListResponse:
    conditions = []
    if family:
        conditions.append(func.lower(Species.family) == family.strip().lower())
    if genus:
        conditions.append(func.lower(Species.genus) == genus.strip().lower())
    if kingdom:
        conditions.append(func.lower(Species.kingdom) == kingdom.strip().lower())
    if rank:
        conditions.append(Species.rank == rank)
    if verification_status is not None:
        conditions.append(Species.verification_status == verification_status)
    if search:
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            func.lower(Species.scientific_name).like(pattern)
            | func.lower(func.coalesce(Species.accepted_name_normalised, "")).like(pattern)
            | Species.id.in_(
                select(SpeciesName.species_id).where(
                    func.lower(SpeciesName.name).like(pattern)
                )
            )
            | Species.id.in_(
                select(TaxonomicSynonym.species_id).where(
                    func.lower(TaxonomicSynonym.synonym_name_normalised).like(pattern)
                )
            )
        )

    total = db.scalar(select(func.count()).select_from(Species).where(*conditions)) or 0
    rows = db.scalars(
        select(Species)
        .where(*conditions)
        .order_by(Species.scientific_name)
        .limit(limit)
        .offset(offset)
    ).all()

    # Domain filtering is applied in Python: `domains` is a JSON array and the
    # containment operator differs between PostgreSQL and SQLite.
    items = [_to_species_read(db, s) for s in rows]
    if domain:
        wanted = domain.strip().lower()
        items = [i for i in items if wanted in [d.lower() for d in (i.domains or [])]]

    return SpeciesListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/statistics", response_model=CatalogueStatisticsResponse)
def get_catalogue_statistics(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> CatalogueStatisticsResponse:
    """Real catalogue counts. Never an estimate, never a target figure."""
    return CatalogueStatisticsResponse(**catalogue_statistics(db))


@router.get("/sources", response_model=TaxonomySourceReference)
def get_source_reference(_: User = Depends(require_any_user)) -> TaxonomySourceReference:
    """The dataset this catalogue imports from, with its actual licence.

    Surfaced so an operator can confirm the licence and attribution before
    running an import, rather than discovering the terms afterwards.
    """
    return TaxonomySourceReference(
        authority="gbif",
        dataset_title=BACKBONE_TITLE,
        licence=BACKBONE_LICENCE,
        licence_url=BACKBONE_LICENCE_URL,
        attribution=BACKBONE_ATTRIBUTION,
        doi=BACKBONE_DOI,
        verified_families=dict(sorted(AGRICULTURAL_TAXA.items())),
        groups={k: list(v) for k, v in sorted(TAXA_GROUPS.items())},
        note=(
            "Only families with a verified backbone key may be imported. A "
            "guessed key would import the wrong taxon under a trusted name, so "
            "unknown families are refused rather than resolved on the fly."
        ),
    )


@router.get("/imports", response_model=list[TaxonomyImportRead])
def list_imports(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[TaxonomyImportRead]:
    """Import history, newest first. One row per import run."""
    rows = db.scalars(
        select(TaxonomyImport).order_by(TaxonomyImport.started_at.desc()).limit(limit)
    ).all()
    return [TaxonomyImportRead.model_validate(r) for r in rows]


@router.get("/species/{species_id}", response_model=SpeciesDetail)
def get_species(
    species_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> SpeciesDetail:
    species = db.get(Species, species_id)
    if species is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Species not found")

    detail = SpeciesDetail.model_validate(_to_species_read(db, species).model_dump())
    detail.names = [
        {
            "language_code": n.language_code,
            "name": n.name,
            "script": n.script,
            "transliteration": n.transliteration,
            "name_type": n.name_type,
            "is_preferred": n.is_preferred,
            "region": n.region,
        }
        for n in db.scalars(
            select(SpeciesName)
            .where(SpeciesName.species_id == species.id)
            .order_by(SpeciesName.language_code, SpeciesName.name)
        )
    ]
    detail.synonyms = [
        {
            "synonym_name": s.synonym_name,
            "authorship": s.authorship,
            "synonym_type": s.synonym_type,
            "authority": s.authority,
        }
        for s in db.scalars(
            select(TaxonomicSynonym)
            .where(TaxonomicSynonym.species_id == species.id)
            .order_by(TaxonomicSynonym.synonym_name)
        )
    ]
    return detail


@router.post(
    "/imports",
    response_model=SpeciesImportResult,
    status_code=status.HTTP_201_CREATED,
)
def start_import(
    payload: SpeciesImportRequest,
    request: Request,
    db: Session = Depends(get_db),
    # Importing a public taxonomy is collection work.
    current_user: User = Depends(require_collector),
) -> SpeciesImportResult:
    """Import accepted species from the GBIF Backbone Taxonomy (CC0 1.0).

    Runs synchronously and is bounded by ``max_species`` so an operator gets a
    definite answer rather than an unbounded crawl. Re-running is safe: species
    are matched on their backbone key and updated rather than duplicated.
    """
    try:
        # Validate the selection before any network call, so a bad family name
        # fails fast instead of part-way through an import.
        selected = (
            {}
            if payload.species and not payload.families and not payload.groups
            else resolve_families(families=payload.families, groups=payload.groups)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    try:
        result = import_species(
            db,
            families=payload.families,
            groups=payload.groups,
            species_names=payload.species,
            max_species=payload.max_species,
            per_family_limit=payload.per_family_limit,
            vernacular_limit=payload.vernacular_limit,
            include_synonyms=payload.include_synonyms,
            actor=audit.user_actor(current_user),
        )
    except GbifError as exc:
        # The upstream authority is unreachable or refused. Not our fault, and
        # not a silent partial success.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"GBIF request failed: {exc}",
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="taxonomy.import_completed",
        actor=audit.user_actor(current_user),
        entity_type="taxonomy_import",
        entity_id=result.import_id if isinstance(result.import_id, uuid.UUID) else None,
        summary=(
            f"GBIF import {result.status}: "
            f"{result.counters.species_created} created, "
            f"{result.counters.species_updated} updated "
            f"across {len(selected)} families and "
            f"{len(payload.species or [])} named species"
        ),
        payload=result.as_dict(),
        ip_address=ip,
        user_agent=user_agent,
    )
    return SpeciesImportResult(**result.as_dict())
