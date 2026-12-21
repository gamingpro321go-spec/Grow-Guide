"""The mobile API the GrowGuide Android application consumes.

Separated from the administration API on purpose. The dashboard's endpoints
assume an authenticated administrator and expose workflow state -- jobs,
permissions, audit, revisions -- that a farmer's phone has no business seeing.
These endpoints expose only published knowledge plus the provenance needed to
judge it, and their shapes are a **contract**: the app ships independently, so a
field cannot be renamed without breaking installed copies.

Authentication
--------------
Read endpoints are unauthenticated by design. Published packages and the
knowledge inside them contain only redistributable, human-approved material, and
an APK must never carry an administrative credential. The Android app never
connects to Supabase or PostgreSQL directly; every privileged operation stays
behind the administration API.

Versioning
----------
``GET /mobile/version`` reports the contract version and the package schema
version this server builds. The app checks both before installing a package, so
a server upgrade cannot hand an old build something it cannot read.
"""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import answers as ai_answers
from app.core.config import settings
from app.database.models import (
    Crop,
    CropVariety,
    CultivationPractice,
    Disease,
    DocumentStatus,
    EntityType,
    GraphEntity,
    KnowledgePackage,
    KnowledgeSource,
    Nutrient,
    NutrientDeficiency,
    PackageStatus,
    PackageVersion,
    Pest,
    SoilType,
    SourceDocument,
    Species,
    SpeciesName,
    TaxonomicSynonym,
    UserSubmission,
    VerificationStatus,
)
from app.database.session import engine, get_db
from app.knowledge import graph as graph_service
from app.knowledge.graph import normalise_name
from app.knowledge.search import search_knowledge, search_statistics
from app.packages.schema import MIN_APP_SCHEMA, PACKAGE_SCHEMA_VERSION

router = APIRouter(prefix="/mobile", tags=["mobile"])

#: The mobile contract version. Bumped only on a BREAKING change to a response
#: shape; additive fields do not bump it, because an installed app ignores
#: fields it does not know.
MOBILE_API_VERSION = "1.0.0"

#: Languages the platform stores content for. Served rather than hardcoded in
#: the app, because a build ships for a year and this list will grow.
SUPPORTED_LANGUAGES: tuple[dict[str, str], ...] = (
    {"code": "en", "name": "English", "native_name": "English"},
    {"code": "ta", "name": "Tamil", "native_name": "தமிழ்"},
    {"code": "hi", "name": "Hindi", "native_name": "हिन्दी"},
    {"code": "te", "name": "Telugu", "native_name": "తెలుగు"},
    {"code": "kn", "name": "Kannada", "native_name": "ಕನ್ನಡ"},
    {"code": "ml", "name": "Malayalam", "native_name": "മലയാളം"},
    {"code": "mr", "name": "Marathi", "native_name": "मराठी"},
    {"code": "bn", "name": "Bengali", "native_name": "বাংলা"},
    {"code": "gu", "name": "Gujarati", "native_name": "ગુજરાતી"},
    {"code": "pa", "name": "Punjabi", "native_name": "ਪੰਜਾਬੀ"},
)

#: Returned where a domain table is empty, so the app shows a reason rather
#: than an unexplained blank screen.
_EMPTY_NOTE = (
    "No records yet. This table is populated from human-approved extractions, "
    "so it stays empty until a permitted source has been processed and reviewed."
)


# --- health and version ----------------------------------------------------


@router.get("/health")
def mobile_health() -> dict:
    """Connectivity check for the app's "Check the server" button.

    Deliberately shallow: it answers "is there a Foundry here and can I reach
    it", and reveals no host names, bucket names or credential state. The
    authenticated /api/v1/health/detailed is for that.
    """
    return {
        "status": "ok",
        "service": "growguide-foundry",
        "mobile_api_version": MOBILE_API_VERSION,
    }


@router.get("/version")
def mobile_version(db: Session = Depends(get_db)) -> dict:
    """What this server supports, so the app can refuse an incompatible pair."""
    published = (
        db.scalar(
            select(func.count())
            .select_from(PackageVersion)
            .where(PackageVersion.status == PackageStatus.PUBLISHED)
        )
        or 0
    )
    return {
        "mobile_api_version": MOBILE_API_VERSION,
        "package_schema_version": PACKAGE_SCHEMA_VERSION,
        "minimum_app_schema": MIN_APP_SCHEMA,
        "server_version": "0.3.0",
        "environment": settings.environment,
        "database_dialect": engine.dialect.name,
        "published_package_versions": published,
        # Honest capability advertisement: the app greys out what the server
        # cannot do instead of failing when a user taps it.
        "capabilities": {
            "offline_packages": True,
            "online_search": True,
            "species_lookup": True,
            "image_identification": False,
            "cloud_ai_assistance": bool(
                settings.anthropic_api_key or settings.google_api_key
            ),
        },
    }


@router.get("/languages")
def mobile_languages(db: Session = Depends(get_db)) -> dict:
    """Languages offered, with the real count of names stored for each."""
    counts = {
        str(row[0]): row[1]
        for row in db.execute(
            select(SpeciesName.language_code, func.count()).group_by(
                SpeciesName.language_code
            )
        ).all()
    }
    return {
        "languages": [
            {**entry, "vernacular_name_count": counts.get(entry["code"], 0)}
            for entry in SUPPORTED_LANGUAGES
        ],
        "default": "en",
        "note": (
            "A language with no stored names is offered for the interface but "
            "has no translated agricultural content yet."
        ),
    }


# --- sync ------------------------------------------------------------------


@router.get("/sync/status")
def sync_status(
    db: Session = Depends(get_db),
    installed: str | None = Query(
        default=None,
        max_length=2000,
        description="Comma-separated 'package_key:version' pairs the app holds.",
    ),
) -> dict:
    """Tell the app what to download, update, or leave alone.

    The app sends what it has and the server answers with the difference, so a
    phone makes one request rather than one per package.
    """
    held: dict[str, str] = {}
    for item in (installed or "").split(","):
        if ":" in item:
            key, _, version = item.partition(":")
            held[key.strip()] = version.strip()

    updates: list[dict] = []
    available: list[dict] = []
    known: set[str] = set()

    for package in db.scalars(
        select(KnowledgePackage).where(KnowledgePackage.is_active.is_(True))
    ):
        known.add(package.package_key)
        current = db.scalar(
            select(PackageVersion).where(
                PackageVersion.package_id == package.id,
                PackageVersion.is_current.is_(True),
                PackageVersion.status == PackageStatus.PUBLISHED,
            )
        )
        if current is None:
            continue
        entry = {
            "package_key": package.package_key,
            "display_name": package.display_name,
            "version": current.version,
            "schema_version": current.schema_version,
            "byte_size": current.byte_size,
            "checksum_sha256": current.checksum_sha256,
            "record_count": current.record_count,
            "language": package.language,
            "region": package.region,
            "download_url": f"/api/v1/packages/{package.package_key}/download",
        }
        if package.package_key in held:
            if held[package.package_key] != current.version:
                updates.append({**entry, "installed_version": held[package.package_key]})
        else:
            available.append(entry)

    return {
        "mobile_api_version": MOBILE_API_VERSION,
        "package_schema_version": PACKAGE_SCHEMA_VERSION,
        "updates": updates,
        "available": available,
        "up_to_date": sorted(
            key
            for key in held
            if key in known and not any(u["package_key"] == key for u in updates)
        ),
        # A package the server has never heard of: the app should offer to
        # remove it rather than keep showing an orphan.
        "unknown_to_server": sorted(key for key in held if key not in known),
    }


# --- search ------------------------------------------------------------------


@router.get("/search")
def mobile_search(
    q: str = Query(..., min_length=2, max_length=200),
    db: Session = Depends(get_db),
    language: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=60),
    region: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(
        default=None, description="species | section | claim. Omit for all."
    ),
    verified_only: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Online agricultural search.

    The app prefers its installed offline package and uses this when the phone
    has a connection and the answer is not held locally. Every result carries
    its source and verification status.
    """
    if kind and kind not in ("species", "section", "claim"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="kind must be one of: species, section, claim",
        )
    response = search_knowledge(
        db,
        q,
        limit=limit,
        offset=offset,
        language=language,
        category=category,
        region=region,
        kinds=(kind,) if kind else ("species", "section", "claim"),
        verified_only=verified_only,
    )
    return response.as_dict()


@router.get("/search/status")
def mobile_search_status(db: Session = Depends(get_db)) -> dict:
    """What is searchable. Real counts, so an empty result is explainable."""
    return search_statistics(db)


# --- species -----------------------------------------------------------------


@router.get("/species")
def list_species(
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    family: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Browse or filter the species catalogue."""
    conditions = []
    if family:
        conditions.append(func.lower(Species.family) == family.lower())
    if q:
        like = f"%{q.lower()}%"
        conditions.append(
            func.lower(Species.scientific_name).like(like)
            | Species.id.in_(
                select(SpeciesName.species_id).where(
                    func.lower(SpeciesName.name).like(like)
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
    return {
        "items": [_species_summary(db, species) for species in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "note": None if total else "The species catalogue has not been imported yet.",
    }


@router.get("/species/{species_id}")
def species_detail(species_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    """One species with its hierarchy, names, synonyms and provenance."""
    species = db.get(Species, species_id)
    if species is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Species not found"
        )

    names = list(
        db.scalars(select(SpeciesName).where(SpeciesName.species_id == species.id))
    )
    synonyms = list(
        db.scalars(
            select(TaxonomicSynonym).where(TaxonomicSynonym.species_id == species.id)
        )
    )
    provenance = (species.extra or {}).get("import", {})
    return {
        "id": str(species.id),
        "scientific_name": species.scientific_name,
        "accepted_name": species.accepted_name,
        "authorship": species.authorship,
        "rank": species.rank,
        "classification": {
            "kingdom": species.kingdom,
            "phylum": species.phylum,
            "class": species.class_name,
            "order": species.order_name,
            "family": species.family,
            "genus": species.genus,
            "specific_epithet": species.specific_epithet,
        },
        "names": [
            {
                "language": n.language_code,
                "name": n.name,
                "transliteration": n.transliteration,
                "preferred": n.is_preferred,
                "region": n.region,
            }
            for n in names
        ],
        "synonyms": [
            {"name": s.synonym_name, "authorship": s.authorship, "type": s.synonym_type}
            for s in synonyms
        ],
        "domains": species.domains or [],
        "external_ids": species.external_ids or {},
        "verification_status": species.verification_status.value,
        # Authoritative for nomenclature is NOT the same as human-verified.
        "is_verified": species.verification_status.value
        in ("human_reviewed", "expert_verified"),
        "provenance": {
            "authority": provenance.get("authority"),
            "dataset": provenance.get("dataset_title"),
            "dataset_version": provenance.get("dataset_version"),
            "licence": provenance.get("licence"),
            "attribution": provenance.get("attribution"),
            "imported_at": provenance.get("imported_at"),
        },
    }


def _species_summary(db: Session, species: Species) -> dict:
    names = list(
        db.scalars(
            select(SpeciesName).where(SpeciesName.species_id == species.id).limit(8)
        )
    )
    return {
        "id": str(species.id),
        "scientific_name": species.scientific_name,
        "family": species.family,
        "genus": species.genus,
        "rank": species.rank,
        "domains": species.domains or [],
        "names": [{"language": n.language_code, "name": n.name} for n in names],
        "verification_status": species.verification_status.value,
    }


# --- agronomic reference data ------------------------------------------------
#
# These read the real domain tables, which are populated from approved
# extractions only. An empty response therefore means nothing has been approved
# yet, and `note` says so rather than leaving the app to guess.


@router.get("/crops")
def list_crops(
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    crop_group: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    conditions = []
    if q:
        conditions.append(func.lower(Crop.name).like(f"%{q.lower()}%"))
    if crop_group:
        conditions.append(func.lower(Crop.crop_group) == crop_group.lower())
    total = db.scalar(select(func.count()).select_from(Crop).where(*conditions)) or 0
    rows = db.scalars(
        select(Crop).where(*conditions).order_by(Crop.name).limit(limit).offset(offset)
    ).all()
    return {
        "items": [
            {
                "id": str(crop.id),
                "name": crop.name,
                "slug": crop.slug,
                "crop_group": crop.crop_group,
                "season": crop.season or [],
                "description": crop.description,
                "species_id": str(crop.species_id) if crop.species_id else None,
            }
            for crop in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "note": None if total else _EMPTY_NOTE,
    }


@router.get("/crops/{crop_id}")
def crop_detail(crop_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    """One crop with its varieties and linked species."""
    crop = db.get(Crop, crop_id)
    if crop is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Crop not found")
    species = db.get(Species, crop.species_id) if crop.species_id else None
    varieties = list(
        db.scalars(select(CropVariety).where(CropVariety.crop_id == crop.id))
    )
    practices = list(
        db.scalars(select(CultivationPractice).where(CultivationPractice.crop_id == crop.id))
    )
    return {
        "id": str(crop.id),
        "name": crop.name,
        "slug": crop.slug,
        "crop_group": crop.crop_group,
        "season": crop.season or [],
        "description": crop.description,
        "species": _species_summary(db, species) if species else None,
        "varieties": [
            {
                "id": str(v.id),
                "name": v.name,
                "released_by": v.released_by,
                "release_year": v.release_year,
                "duration_days": [v.duration_days_min, v.duration_days_max],
                # The original wording is kept alongside the parsed number so a
                # farmer sees what the source actually said, not only our
                # normalisation of it.
                "yield_value": v.yield_value,
                "yield_unit": v.yield_unit,
                "yield_original_text": v.yield_original_text,
                "recommended_regions": v.recommended_regions or [],
            }
            for v in varieties
        ],
        "practice_count": len(practices),
    }


@router.get("/soil-types")
def list_soil_types(
    db: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    total = db.scalar(select(func.count()).select_from(SoilType)) or 0
    rows = db.scalars(
        select(SoilType).order_by(SoilType.name).limit(limit).offset(offset)
    ).all()
    return {
        "items": [{"id": str(s.id), "name": s.name} for s in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "note": None if total else _EMPTY_NOTE,
    }


@router.get("/nutrients")
def list_nutrients(
    db: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    total = db.scalar(select(func.count()).select_from(Nutrient)) or 0
    rows = db.scalars(
        select(Nutrient).order_by(Nutrient.name).limit(limit).offset(offset)
    ).all()
    return {
        "items": [{"id": str(n.id), "name": n.name} for n in rows],
        "total": total,
        "deficiency_records": db.scalar(
            select(func.count()).select_from(NutrientDeficiency)
        )
        or 0,
        "limit": limit,
        "offset": offset,
        "note": None if total else _EMPTY_NOTE,
    }


@router.get("/pests")
def list_pests(
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    conditions = []
    if q:
        like = f"%{q.lower()}%"
        conditions.append(
            func.lower(Pest.name).like(like)
            | func.lower(func.coalesce(Pest.scientific_name, "")).like(like)
        )
    total = db.scalar(select(func.count()).select_from(Pest).where(*conditions)) or 0
    rows = db.scalars(
        select(Pest).where(*conditions).order_by(Pest.name).limit(limit).offset(offset)
    ).all()
    return {
        "items": [
            {"id": str(p.id), "name": p.name, "scientific_name": p.scientific_name}
            for p in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "note": None if total else _EMPTY_NOTE,
    }


@router.get("/diseases")
def list_diseases(
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    conditions = []
    if q:
        conditions.append(func.lower(Disease.name).like(f"%{q.lower()}%"))
    total = db.scalar(select(func.count()).select_from(Disease).where(*conditions)) or 0
    rows = db.scalars(
        select(Disease)
        .where(*conditions)
        .order_by(Disease.name)
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [{"id": str(d.id), "name": d.name} for d in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "note": None if total else _EMPTY_NOTE,
    }


# --- sources -------------------------------------------------------------


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)) -> dict:
    """Sources contributing approved content, for an attribution screen.

    Only sources that actually contribute published content are listed. A
    source the platform merely audited is not something to credit on a farmer's
    phone as though it had supplied knowledge.
    """
    contributing = select(SourceDocument.source_id).where(
        SourceDocument.status == DocumentStatus.APPROVED
    )
    rows = db.scalars(
        select(KnowledgeSource)
        .where(KnowledgeSource.id.in_(contributing))
        .order_by(KnowledgeSource.name)
    ).all()
    return {
        "sources": [
            {
                "id": str(s.id),
                "name": s.name,
                "organisation": s.organisation,
                "url": s.base_url,
                "licence": s.licence,
                "licence_url": s.licence_url,
                "attribution": s.attribution_text,
                "region": s.region,
                "country": s.country,
            }
            for s in rows
        ],
        "count": len(rows),
        "note": (
            "Sources that contribute approved content. The attribution shown "
            "here must be reproduced wherever their content is displayed."
        ),
    }



# --- grounded answers and graph browsing ----------------------------------
#
# Two capabilities the app previously had no way to reach. Both are gated far
# more tightly than their administration equivalents:
#
# * Only sources with a recorded *redistribution* grant contribute. The admin
#   API accepts extract_content, which permits internal processing; sending
#   that text to an app on someone's phone is redistribution and needs its own
#   grant. Conflating the two would turn an internal permission into a public
#   one by accident.
# * Only human-verified graph facts are returned. Machine-extracted candidates
#   are exactly what a farmer must not be shown.
#
# These exist mainly so a grower with no API key of their own still gets
# answers with real citations rather than nothing.


@router.post("/ask", response_model=dict)
def mobile_ask(
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    """Answer a question from redistributable material, with citations.

    Never generates an answer without source passages behind it. If nothing
    relevant has been collected and cleared for redistribution, it says so --
    which is the correct answer, and a far better one than a plausible
    fabrication reaching someone about to apply a chemical.
    """
    question = str(payload.get("question") or "").strip()
    if len(question) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Ask a question of at least three characters.",
        )

    answer = ai_answers.answer_question(
        db,
        question=question,
        limit=6,
        # The two gates that make this safe to serve unauthenticated.
        redistributable_only=True,
        verified_claims_only=True,
        # Generation stays available, but only ever over retrieved passages.
        allow_generation=bool(payload.get("allow_generation", True)),
    )

    body = answer.as_dict()
    # Trimmed to what a phone needs; the admin fields stay on the admin API.
    return {
        "question": body["question"],
        "mode": body["mode"],
        "answer": body["answer"],
        "generated": body["generated"],
        "citations": [
            {
                "citation": p["citation"],
                "source_name": p["source_name"],
                "url": p["url"],
                "page_number": p["page_number"],
                "text": p["text"],
            }
            for p in body["passages"]
        ],
        "claims": [
            {
                "statement": c["statement"],
                "crop_name": c["crop_name"],
                "region": c["region"],
                "season": c["season"],
                "value_as_written": c["original_value_text"],
                "verification_status": c["verification_status"],
                "source_url": c["source_url"],
            }
            for c in body["claims"]
        ],
        "verification_notice": body["verification_notice"],
        "redistribution_notice": (
            "Only sources that have granted redistribution contribute to this "
            "answer. Attribution shown with each citation must be kept if the "
            "text is displayed or shared."
        ),
    }


@router.get("/graph/entities", response_model=dict)
def mobile_graph_entities(
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    entity_type: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=40, ge=1, le=100),
) -> dict:
    """Search verified graph entities.

    Unverified and machine-extracted entities are excluded entirely: a
    candidate awaiting review is not knowledge, and the phone has no way to
    show that distinction usefully.
    """
    conditions = [
        GraphEntity.merged_into_id.is_(None),
        GraphEntity.is_active.is_(True),
        GraphEntity.verification_status.in_(
            [VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED]
        ),
    ]
    if entity_type:
        try:
            conditions.append(GraphEntity.entity_type == EntityType(entity_type))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{entity_type!r} is not a known entity type.",
            ) from exc
    if q and q.strip():
        pattern = f"%{normalise_name(q)}%"
        conditions.append(GraphEntity.normalised_name.like(pattern))

    rows = db.scalars(
        select(GraphEntity)
        .where(*conditions)
        .order_by(GraphEntity.name)
        .limit(limit)
    ).all()
    return {
        "entities": [
            {
                "id": str(e.id),
                "name": e.name,
                "entity_type": e.entity_type.value,
                "scientific_name": e.scientific_name,
                "aliases": e.aliases or [],
                "description": e.description,
                "verification_status": e.verification_status.value,
            }
            for e in rows
        ],
        "count": len(rows),
        "note": (
            "Only entities a reviewer has verified are returned. Candidates "
            "awaiting review are not included."
        ),
    }


@router.get("/graph/entities/{entity_id}/related", response_model=dict)
def mobile_graph_related(
    entity_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:
    """What is verifiably known to relate to this entity.

    Only human-verified relationships, each with the document or claim it came
    from, so a grower can see why the platform believes it.
    """
    entity = db.get(GraphEntity, entity_id)
    if entity is None or entity.verification_status not in {
        VerificationStatus.HUMAN_REVIEWED,
        VerificationStatus.EXPERT_VERIFIED,
    }:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No verified entity with that id.",
        )

    neighbours = graph_service.neighbours(db, entity=entity, verified_only=True)
    return {
        "entity": {
            "id": str(entity.id),
            "name": entity.name,
            "entity_type": entity.entity_type.value,
        },
        "related": [
            {
                "name": n.entity_name,
                "entity_type": n.entity_type,
                "relationship": n.relationship_type,
                "direction": n.direction,
                "conditions": n.qualifiers,
                "has_source": bool(n.source_document_id or n.claim_id),
            }
            for n in neighbours
        ],
        "count": len(neighbours),
        "note": (
            "Only relationships a reviewer has verified. A relationship that "
            "applies only in a particular region or season states that in its "
            "conditions, and must not be applied outside them."
        ),
    }


class MobileSubmissionRequest(BaseModel):
    submission_type: Literal["observation", "question", "correction", "pest_report"] = (
        "observation"
    )
    crop_or_subject: str | None = Field(default=None, max_length=160)
    title: str = Field(..., min_length=3, max_length=200)
    details: str = Field(..., min_length=5, max_length=4000)
    region: str | None = Field(default=None, max_length=160)
    language_code: str = Field(default="en", max_length=16)
    reporter_name: str | None = Field(default=None, max_length=120)
    client_app_version: str | None = Field(default=None, max_length=32)
    metadata: dict = Field(default_factory=dict)


@router.post("/submissions", status_code=status.HTTP_201_CREATED)
def mobile_submit(
    payload: MobileSubmissionRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Receive a field observation, question, or correction from the mobile app.

    Unauthenticated by design so farmers using the Play Store app can report
    issues or ask unanswered questions without an admin account. Every item
    is stored in ``pending`` status and never enters the knowledge base until
    an administrator or reviewer inspects it in the Foundry dashboard.
    """
    row = UserSubmission(
        submission_type=payload.submission_type,
        crop_or_subject=(payload.crop_or_subject or "").strip() or None,
        title=payload.title.strip(),
        details=payload.details.strip(),
        region=(payload.region or "").strip() or None,
        language_code=(payload.language_code or "en").strip()[:16] or "en",
        reporter_name=(payload.reporter_name or "").strip() or None,
        status="pending",
        client_app_version=(payload.client_app_version or "").strip() or None,
        metadata_json=payload.metadata if isinstance(payload.metadata, dict) else {},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": str(row.id),
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "message": "Received. Our agricultural team will review this.",
    }


__all__ = ["MOBILE_API_VERSION", "SUPPORTED_LANGUAGES", "router"]
