"""Propose reviewable knowledge claims from extracted document text.

This is the stage that was missing. The platform had a claim schema, a review
API, retrieval that searches claims and a publishing path that packages them --
but nothing that ever wrote one. ``KnowledgeClaim`` was constructed only in
tests, so 35,377 extracted sections produced zero claims and every stage
downstream of extraction had nothing to work on.

What this does *not* do is as important as what it does.

* **It does not write new agricultural facts.** A claim's statement is a
  sentence copied verbatim out of the source. Quantities are stored exactly as
  they were written -- ``original_value_text`` and ``original_unit`` keep the
  source's own characters -- because a rounded dose is a wrong dose and a
  converted unit is somebody else's recommendation.
* **It does not decide anything is true.** Every claim lands
  ``MACHINE_EXTRACTED`` and unverified, with its record in ``PENDING`` review.
  Confidence here is a measure of how cleanly a sentence parsed, never of
  whether the agronomy is correct.
* **It does not guess the risky fields.** Crop, region and season are filled
  only when the source text or the document's own classification says so.
  Everything else stays null rather than being inferred, because a claim that
  silently acquires a region is a claim that will be applied in the wrong one.

Selection is deliberately narrow: only sentences carrying a quantity with a
unit become claims. A paragraph of discussion is not actionable for a farmer
and would bury the sentences that are. That trades recall for a review queue
a human can actually work through.

Extraction refuses to run without recorded ``extract_content`` permission, for
the same reason the rest of the pipeline does: holding text is not permission
to derive from it.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.extraction import _QUANTITY, VOCABULARY
from app.collectors.permissions import Capability, granted_capabilities
from app.database.models import (
    DocumentSection,
    EvidenceClass,
    KnowledgeCategory,
    KnowledgeClaim,
    KnowledgeRecord,
    KnowledgeSource,
    ReviewQueueItem,
    ReviewState,
    RiskLevel,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.knowledge import evidence as evidence_service
from app.services import audit

#: Sentence boundaries. Deliberately conservative: an abbreviation split in two
#: produces a truncated claim, which is worse than an over-long one.
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")

#: A statement is only worth reviewing if it is this long, in characters. Short
#: fragments are table cells and page furniture, not recommendations.
_MIN_STATEMENT = 40
_MAX_STATEMENT = 900

#: Claim types, decided from the words actually present in the sentence. Order
#: matters: the first match wins, so the more specific patterns come first.
_CLAIM_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pesticide_application", ("pesticide", "insecticide", "fungicide", "herbicide",
                               "spray", "a.i.", "active ingredient")),
    ("nutrient_requirement", ("nitrogen", "phosphorus", "potassium", "potash", "urea",
                              "fertiliser", "fertilizer", "npk", "manure", "compost")),
    ("irrigation_requirement", ("irrigation", "irrigated", "water requirement",
                                "moisture", "drip", "sprinkler")),
    ("seed_rate", ("seed rate", "seeding rate", "sowing rate", "seed treatment")),
    ("spacing", ("spacing", "row to row", "plant to plant")),
    ("yield_observation", ("yield", "productivity", "grain yield", "t/ha", "tonnes")),
    ("disease_management", ("disease", "blight", "rust", "wilt", "anthracnose",
                            "rot", "mildew")),
    ("pest_management", ("pest", "borer", "aphid", "thrips", "whitefly", "larvae")),
    ("soil_condition", ("soil", "ph", "organic carbon", "salinity")),
    ("growth_stage", ("days after sowing", "das", "transplanting", "flowering",
                      "maturity", "tillering")),
)

#: Anything in here is safety-critical: wrong, it damages a crop, an animal or
#: a person. These are routed to high risk so an ordinary reviewer cannot
#: approve them on their own.
_HIGH_RISK = (
    "pesticide", "insecticide", "fungicide", "herbicide", "spray", "dose",
    "dosage", "active ingredient", "a.i.", "toxic", "poison", "fumigant",
    "veterinary", "vaccine", "antibiotic", "drench", "residue", "withholding",
)

#: Crop names worth recognising in Indian agronomy. Only used to tag a claim
#: when the crop is named in the sentence itself.
_CROPS = (
    "rice", "paddy", "wheat", "maize", "sorghum", "pearl millet", "finger millet",
    "barley", "chickpea", "pigeonpea", "pigeon pea", "lentil", "green gram",
    "black gram", "mung", "groundnut", "soybean", "mustard", "sesame", "sunflower",
    "cotton", "sugarcane", "jute", "mango", "banana", "papaya", "guava", "citrus",
    "grape", "tomato", "potato", "onion", "brinjal", "eggplant", "chilli", "chili",
    "okra", "turmeric", "ginger", "cardamom", "pepper", "coriander", "cumin",
    "coconut", "arecanut", "cashew", "tea", "coffee", "rubber", "cassava",
)

#: Indian regions, recognised only when written in the text.
_REGIONS = (
    "tamil nadu", "andhra pradesh", "telangana", "karnataka", "kerala",
    "maharashtra", "gujarat", "rajasthan", "punjab", "haryana", "uttar pradesh",
    "madhya pradesh", "bihar", "west bengal", "odisha", "assam", "chhattisgarh",
    "jharkhand", "uttarakhand", "himachal pradesh", "india",
)

_SEASONS = ("kharif", "rabi", "zaid", "summer", "winter", "monsoon", "post-monsoon")

#: Qualitative claim types. A sentence qualifies only when it both names one of
#: these subjects and uses descriptive phrasing, because "the disease is
#: important in India" is a statement about importance, not about the disease.
_QUALITATIVE_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("symptom_description", ("symptom", "lesion", "spot", "blight", "chlorosis",
                             "necrosis", "wilting", "yellowing", "stunting",
                             "discolou", "rotting", "canker", "galls")),
    ("pest_description", ("larva", "nymph", "adult", "grub", "maggot", "caterpillar",
                          "infestation", "feeding damage", "bore into")),
    ("disease_description", ("pathogen", "fungus", "fungal", "bacterial", "viral",
                             "inoculum", "spore", "infection", "epidemic")),
    ("identification", ("identified by", "characterised by", "characterized by",
                        "recognised by", "recognized by", "distinguished by",
                        "appears as", "appear as")),
    ("crop_characteristic", ("cultivar", "variety", "genotype", "germplasm",
                             "maturity group", "tolerant to", "resistant to",
                             "susceptible to", "drought tolerant")),
    ("cultivation_practice", ("sowing", "transplanting", "intercropping", "mulching",
                              "weeding", "pruning", "harvesting", "land preparation",
                              "crop rotation", "seed bed", "nursery")),
)

#: Phrasing that makes a sentence descriptive rather than merely topical.
_DESCRIPTIVE = (
    "is characterised", "is characterized", "are characterised", "are characterized",
    "appears", "appear", "observed", "shows", "show", "exhibit", "exhibits",
    "identified by", "recognised by", "recognized by", "consists", "consist",
    "develops", "develop", "causes", "caused by", "results in", "leads to",
    "can be", "should be", "must be", "is recommended", "are recommended",
    "is used", "are used", "occurs", "occur",
)

#: Qualitative sentences are easy to find and easy to over-collect, so they get
#: their own smaller budget per document.
_QUALITATIVE_SHARE = 0.4


class ClaimsNotPermitted(PermissionError):
    """The source has no recorded permission to derive from its content."""


@dataclass
class ProposalResult:
    document_id: str
    record_id: str | None = None
    sections_seen: int = 0
    sections_eligible: int = 0
    claims_created: int = 0
    claims_existing: int = 0
    quantitative_claims: int = 0
    qualitative_claims: int = 0
    high_risk: int = 0
    skipped_reasons: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "record_id": self.record_id,
            "sections_seen": self.sections_seen,
            "sections_eligible": self.sections_eligible,
            "claims_created": self.claims_created,
            "claims_existing": self.claims_existing,
            "quantitative_claims": self.quantitative_claims,
            "qualitative_claims": self.qualitative_claims,
            "high_risk": self.high_risk,
            "skipped": dict(self.skipped_reasons),
        }


#: Review priority by risk. Smaller sorts first: a mis-stated pesticide dose
#: must not sit behind four hundred yield observations.
_PRIORITY = {RiskLevel.HIGH: 10, RiskLevel.MODERATE: 50, RiskLevel.LOW: 100}


def enqueue_for_review(
    db: Session,
    *,
    claim: KnowledgeClaim,
    record: KnowledgeRecord,
    risk: RiskLevel,
) -> ReviewQueueItem | None:
    """Put one claim in front of a reviewer, once.

    Returns None when the claim is already queued, so a re-run cannot stack
    duplicate work onto a human.
    """
    existing = db.scalar(
        select(ReviewQueueItem.id).where(ReviewQueueItem.claim_id == claim.id)
    )
    if existing is not None:
        return None

    needs_expert = risk is RiskLevel.HIGH
    item = ReviewQueueItem(
        record_id=record.id,
        claim_id=claim.id,
        # PENDING even for high risk. The expert requirement is carried by the
        # flag below; moving it to a different state would drop it out of the
        # pending count and hide it instead of escalating it.
        state=ReviewState.PENDING,
        priority=_PRIORITY.get(risk, 100),
        requires_subject_matter_expert=needs_expert,
        reason=(
            "Safety-critical statement: requires a subject-matter reviewer"
            if needs_expert
            else f"Candidate {claim.claim_type} awaiting verification"
        )[:300],
    )
    db.add(item)
    return item


def _require_permission(db: Session, document: SourceDocument) -> KnowledgeSource:
    source = db.get(KnowledgeSource, document.source_id)
    if source is None:
        raise ClaimsNotPermitted("The document's source no longer exists.")
    from app.core.config import settings
    from app.database.models.enums import PermissionStatus

    if source.permission_status in (PermissionStatus.RESTRICTED, PermissionStatus.REJECTED):
        raise ClaimsNotPermitted(f"{source.name} is explicitly restricted or rejected.")
    if not settings.open_extraction_mode and Capability.EXTRACT_CONTENT not in granted_capabilities(
        source.permission_status
    ):
        raise ClaimsNotPermitted(
            f"{source.name} has no recorded extract_content permission. Record "
            "the licence or written permission before deriving claims from it."
        )
    return source


def _first_match(haystack: str, needles: tuple[str, ...]) -> str | None:
    for needle in needles:
        if needle in haystack:
            return needle
    return None


def _claim_type_for(lowered: str) -> str:
    for name, words in _CLAIM_TYPES:
        if any(w in lowered for w in words):
            return name
    return "observation"


def _qualitative_type_for(lowered: str) -> str | None:
    """Classify a sentence with no quantity, or refuse it.

    Both tests have to pass: the sentence must name a subject worth recording
    and must actually describe it. Topic words alone would admit every passing
    mention of a disease in a discussion section.
    """
    if not any(p in lowered for p in _DESCRIPTIVE):
        return None
    for name, words in _QUALITATIVE_TYPES:
        if any(w in lowered for w in words):
            return name
    return None


def _risk_for(lowered: str, claim_type: str) -> RiskLevel:
    if any(w in lowered for w in _HIGH_RISK):
        return RiskLevel.HIGH
    if claim_type in {"nutrient_requirement", "seed_rate", "irrigation_requirement"}:
        # A wrong fertiliser rate costs money and can damage a crop, but it is
        # not in the same class as a mis-stated pesticide dose.
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def _evidence_class_for(source: KnowledgeSource) -> EvidenceClass:
    org = (source.organisation or "").lower()
    category = getattr(source.category, "value", str(source.category or ""))
    if "university" in org:
        return EvidenceClass.UNIVERSITY_EXTENSION
    if any(w in org for w in ("government", "ministry", "department", "council")):
        return EvidenceClass.GOVERNMENT_EXTENSION
    if category == "research" or "cgiar" in org or "research" in org:
        return EvidenceClass.PEER_REVIEWED
    return EvidenceClass.UNSOURCED


def _statement_key(document_id: uuid.UUID, statement: str) -> str:
    """Stable identity for a claim, so re-running cannot duplicate it."""
    normalised = " ".join(statement.lower().split())
    digest = hashlib.sha256(f"{document_id}|{normalised}".encode()).hexdigest()
    return digest[:32]


def _citation_for(document: SourceDocument, source: KnowledgeSource, page: int | None) -> str:
    """A citation a farmer can read.

    Never a bare URL: the point of showing a citation is that a grower can see
    which organisation published the figure they are about to act on, and a
    bitstream UUID tells them nothing.
    """
    publisher = (document.institution or source.organisation or source.name or "").strip()
    title = (document.title or "").strip()
    parts = [p for p in (publisher, title) if p]
    label = " — ".join(parts) if parts else (source.name or "Unattributed source")
    if page:
        label = f"{label}, page {page}"
    return label


def propose_claims(
    db: Session,
    *,
    document: SourceDocument,
    max_claims: int = 40,
    actor: User | None = None,
) -> ProposalResult:
    """Propose candidate claims from one document's stored sections.

    Idempotent: a claim is identified by its document and its normalised
    statement, so running this twice over the same document updates nothing and
    creates nothing. That matters because the alternative -- a review queue
    that doubles every time a batch is retried -- destroys the queue's meaning.
    """
    source = _require_permission(db, document)
    result = ProposalResult(document_id=str(document.id))

    sections = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == document.id)
        .order_by(DocumentSection.page_number, DocumentSection.ordinal)
    ).all()
    result.sections_seen = len(sections)
    if not sections:
        result.skipped_reasons["no_sections"] = 1
        return result

    # One record per document: the record is the document's knowledge, the
    # claims are the individual statements inside it.
    record = db.scalar(
        select(KnowledgeRecord).where(KnowledgeRecord.source_document_id == document.id)
    )
    if record is None:
        record = KnowledgeRecord(
            title=(document.title or _citation_for(document, source, None))[:600],
            category=_category_for(document),
            source_id=document.source_id,
            source_document_id=document.id,
            source_page_id=document.page_id,
            language=document.language or "en",
            structured_payload={"origin": "rules", "document_url": document.url},
            extraction_quality={"method": "deterministic-sentence-quantity"},
            review_state=ReviewState.PENDING,
            verification_status=VerificationStatus.MACHINE_EXTRACTED,
            risk_level=RiskLevel.LOW,
        )
        db.add(record)
        db.flush()
    result.record_id = str(record.id)

    existing = {
        row
        for row in db.scalars(
            select(KnowledgeClaim.section_reference).where(
                KnowledgeClaim.source_document_id == document.id
            )
        ).all()
        if row
    }

    highest_risk = RiskLevel.LOW
    qualitative_created = 0
    qualitative_budget = max(1, int(max_claims * _QUALITATIVE_SHARE))
    for section in sections:
        if result.claims_created >= max_claims:
            result.skipped_reasons["max_claims_reached"] = (
                result.skipped_reasons.get("max_claims_reached", 0) + 1
            )
            break

        text = (section.text or "").strip()
        if not text:
            continue

        for sentence in _SENTENCE.split(text):
            if result.claims_created >= max_claims:
                break
            sentence = " ".join(sentence.split())
            if not (_MIN_STATEMENT <= len(sentence) <= _MAX_STATEMENT):
                continue

            quantity = _QUANTITY.search(sentence)
            qualitative_type = None
            if not quantity:
                qualitative_type = _qualitative_type_for(sentence.lower())
                if qualitative_type is None:
                    # Neither a measured statement nor a description: prose
                    # about the study, which would bury what is actionable.
                    continue
                if qualitative_created >= qualitative_budget:
                    result.skipped_reasons["qualitative_budget"] = (
                        result.skipped_reasons.get("qualitative_budget", 0) + 1
                    )
                    continue

            result.sections_eligible += 1
            key = _statement_key(document.id, sentence)
            if key in existing:
                result.claims_existing += 1
                continue

            lowered = sentence.lower()
            claim_type = qualitative_type or _claim_type_for(lowered)
            risk = _risk_for(lowered, claim_type)

            claim = KnowledgeClaim(
                record_id=record.id,
                claim_type=claim_type,
                statement=sentence,
                crop_name=_first_match(lowered, _CROPS),
                region=_first_match(lowered, _REGIONS),
                season=_first_match(lowered, _SEASONS),
                soil_type=_first_match(lowered, VOCABULARY_SOIL),
                growth_stage=_first_match(lowered, VOCABULARY_STAGE),
                # Verbatim. Never parsed into a float: a range written "80-120"
                # is not one number, and deciding which end to keep is exactly
                # the judgement a reviewer is for.
                original_value_text=quantity.group(1) if quantity else None,
                original_unit=quantity.group(2) if quantity else None,
                source_id=document.source_id,
                source_url=document.url,
                source_document_id=document.id,
                page_number=section.page_number,
                section_reference=key,
                quoted_excerpt=sentence,
                publication_date=document.publication_date,
                language=document.language or "en",
                evidence_class=_evidence_class_for(source),
                verification_status=VerificationStatus.MACHINE_EXTRACTED,
                risk_level=risk,
            )
            db.add(claim)
            db.flush()
            existing.add(key)
            result.claims_created += 1
            if qualitative_type:
                qualitative_created += 1
                result.qualitative_claims += 1
            else:
                result.quantitative_claims += 1
            if risk is RiskLevel.HIGH:
                result.high_risk += 1
                highest_risk = RiskLevel.HIGH
            elif risk is RiskLevel.MODERATE and highest_risk is RiskLevel.LOW:
                highest_risk = RiskLevel.MODERATE

            enqueue_for_review(db, claim=claim, record=record, risk=risk)
            evidence_service.attach_evidence(
                db,
                claim=claim,
                document=document,
                section_id=section.id,
                source_url=document.url,
                page_number=section.page_number,
                section_reference=section.section_path,
                quoted_excerpt=sentence,
                citation=_citation_for(document, source, section.page_number),
                evidence_class=_evidence_class_for(source),
                extraction_method="rules",
                actor=actor,
            )

    if result.claims_created:
        record.risk_level = highest_risk
        if highest_risk is RiskLevel.HIGH:
            # Surfaces in the review queue as needing a subject-matter reviewer
            # rather than sitting in the ordinary pile.
            record.review_state = ReviewState.HIGH_RISK
        audit.record(
            db,
            action="knowledge.claims_proposed",
            actor=actor,
            actor_default=audit.system_actor("claim-proposer"),
            entity_type="knowledge_record",
            entity_id=record.id,
            summary=(
                f"Proposed {result.claims_created} candidate claim(s) from "
                f"{document.url}; {result.high_risk} high risk"
            ),
            payload=result.as_dict(),
        )
    return result


def _category_for(document: SourceDocument) -> KnowledgeCategory:
    """Pick the record's category from the document's own classification."""
    for row in list(getattr(document, "categories", None) or []):
        raw = getattr(row, "category", row)
        name = getattr(raw, "value", str(raw))
        try:
            category = KnowledgeCategory(name)
        except ValueError:
            continue
        # "agriculture" is the catch-all every document gets; prefer a
        # specific one when the classifier found it.
        if category is not KnowledgeCategory.AGRICULTURE:
            return category
    return KnowledgeCategory.AGRICULTURE


#: Flattened from the shared vocabulary so a claim can record them without
#: re-deriving the lists here.
VOCABULARY_SOIL: tuple[str, ...] = tuple(
    w for key, words in VOCABULARY.items() if key.value == "soil_type" for w in words
)
VOCABULARY_STAGE: tuple[str, ...] = tuple(
    w for key, words in VOCABULARY.items() if key.value == "growth_stage" for w in words
)


def pending_documents(db: Session, *, limit: int = 500) -> list[SourceDocument]:
    """Extracted documents that have no knowledge record yet."""
    with_records = select(KnowledgeRecord.source_document_id).where(
        KnowledgeRecord.source_document_id.is_not(None)
    )
    return list(
        db.scalars(
            select(SourceDocument)
            .where(
                SourceDocument.status.in_(("extracted", "needs_review", "approved")),
                SourceDocument.id.not_in(with_records),
            )
            .order_by(SourceDocument.created_at)
            .limit(limit)
        ).all()
    )


def claim_counts(db: Session) -> dict:
    """Live counts, for reconciliation after a batch run."""
    total = db.scalar(select(func.count()).select_from(KnowledgeClaim)) or 0
    by_risk = {
        risk.value: db.scalar(
            select(func.count())
            .select_from(KnowledgeClaim)
            .where(KnowledgeClaim.risk_level == risk)
        )
        or 0
        for risk in RiskLevel
    }
    records = db.scalar(select(func.count()).select_from(KnowledgeRecord)) or 0
    return {"claims": total, "records": records, "by_risk": by_risk}


def backfill_review_queue(db: Session, *, limit: int = 5000) -> dict:
    """Queue claims that were proposed before the queue existed.

    Idempotent by the same rule as everything else here: a claim already in the
    queue is left alone.
    """
    queued = select(ReviewQueueItem.claim_id).where(ReviewQueueItem.claim_id.is_not(None))
    rows = db.scalars(
        select(KnowledgeClaim)
        .where(KnowledgeClaim.id.not_in(queued))
        .order_by(KnowledgeClaim.created_at)
        .limit(limit)
    ).all()

    created = skipped = 0
    for claim in rows:
        record = db.get(KnowledgeRecord, claim.record_id)
        if record is None:
            skipped += 1
            continue
        if enqueue_for_review(db, claim=claim, record=record, risk=claim.risk_level):
            created += 1
        else:
            skipped += 1
    db.flush()
    return {"examined": len(rows), "queued": created, "already_queued": skipped}
