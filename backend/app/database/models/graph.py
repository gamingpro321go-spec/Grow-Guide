"""The agricultural knowledge graph.

Built on the existing PostgreSQL database rather than a separate graph engine.
At the scale this platform will reach -- tens of thousands of entities, not
billions -- a relational edge table with the right indexes answers traversal
queries perfectly well, and it keeps the graph inside the same transaction and
the same backup as the knowledge it describes. Introducing a graph database
would also mean another service to pay for and keep alive.

Two tables carry the whole graph:

* :class:`GraphEntity` -- a node. Deliberately generic, with ``entity_type``
  naming what it is, so a new domain does not need a schema change. Where a
  node corresponds to a row that already exists (a species, a crop, a
  document), ``subject_type``/``subject_id`` point at it rather than copying
  its fields.
* :class:`GraphRelationship` -- a directed, typed edge carrying its own
  provenance and confidence.

The design rule that matters: **an edge is a claim about the world, so it is
evidence-bearing.** Every relationship records where it came from and how far
it has been checked, and ``claim_id``/``evidence_id`` tie it back to the
Claims and Evidence module. A graph of unattributed assertions would be
exactly the thing this platform exists to avoid.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import (
    EntityType,
    RelationshipType,
    VerificationStatus,
)
from app.database.types import GUID, JSONBType, StringArray


class GraphEntity(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A node in the knowledge graph."""

    __tablename__ = "graph_entities"
    __table_args__ = (
        # One canonical node per (type, normalised name). This is what makes
        # "Oryza sativa" and "oryza  sativa" the same node rather than two.
        UniqueConstraint(
            "entity_type", "normalised_name", name="uq_graph_entities_type_name"
        ),
        Index("ix_graph_entities_subject", "subject_type", "subject_id"),
        Index("ix_graph_entities_type_status", "entity_type", "verification_status"),
    )

    entity_type: Mapped[EntityType] = mapped_column(
        Enum(EntityType, native_enum=False, length=40), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    #: Lowercased, whitespace-collapsed, punctuation-stripped. The dedupe key.
    normalised_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    #: Alternative spellings, vernacular names and abbreviations that resolve
    #: to this node. Searched alongside ``name``.
    aliases: Mapped[list[str]] = mapped_column(StringArray, default=list)
    scientific_name: Mapped[str | None] = mapped_column(String(300), index=True)
    description: Mapped[str | None] = mapped_column(Text)

    # --- link to the row this node describes, if any --------------------
    #: e.g. "species", "crop", "source_document". Lets the graph reference
    #: existing records without duplicating their fields.
    subject_type: Mapped[str | None] = mapped_column(String(60))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(GUID())

    #: Free-form domain attributes, e.g. {"ph_min": 5.5, "season": "kharif"}.
    #: Anything promoted to a real column stops living here.
    attributes: Mapped[dict] = mapped_column(JSONBType, default=dict)
    #: External authority identifiers, e.g. {"gbif": "2703465"}.
    external_ids: Mapped[dict] = mapped_column(JSONBType, default=dict)

    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
    )
    #: How the node came to exist: manual | rules | ai | import.
    created_method: Mapped[str] = mapped_column(
        String(20), default="manual", nullable=False
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="SET NULL"), index=True
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: Set when this node was merged into another during deduplication. The
    #: row is kept so old references still resolve.
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("graph_entities.id", ondelete="SET NULL"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    outgoing: Mapped[list[GraphRelationship]] = relationship(
        back_populates="subject",
        foreign_keys="GraphRelationship.subject_entity_id",
        cascade="all, delete-orphan",
    )


class GraphRelationship(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A directed, typed, evidence-bearing edge."""

    __tablename__ = "graph_relationships"
    __table_args__ = (
        # The same assertion from the same source is one edge, not many.
        UniqueConstraint(
            "subject_entity_id",
            "relationship_type",
            "object_entity_id",
            "source_document_id",
            name="uq_graph_relationship_triple",
        ),
        Index("ix_graph_rel_subject", "subject_entity_id", "relationship_type"),
        Index("ix_graph_rel_object", "object_entity_id", "relationship_type"),
        Index("ix_graph_rel_review", "verification_status", "is_active"),
    )

    subject_entity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("graph_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relationship_type: Mapped[RelationshipType] = mapped_column(
        Enum(RelationshipType, native_enum=False, length=50), nullable=False, index=True
    )
    object_entity_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("graph_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )

    #: Conditions under which the edge holds -- region, season, growth stage.
    #: Two edges that disagree but differ here are not contradictory.
    qualifiers: Mapped[dict] = mapped_column(JSONBType, default=dict)
    attributes: Mapped[dict] = mapped_column(JSONBType, default=dict)

    # --- provenance: why anyone should believe this edge ----------------
    claim_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="SET NULL"), index=True
    )
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("evidence_records.id", ondelete="SET NULL"), index=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="SET NULL"), index=True
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL"), index=True
    )

    #: Model confidence when extracted automatically. Diagnostic only -- it is
    #: never treated as verification, exactly as in the evidence module.
    confidence: Mapped[float | None] = mapped_column(Float)
    created_method: Mapped[str] = mapped_column(
        String(20), default="manual", nullable=False
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)

    #: Retired rather than deleted, so the history of what was once asserted
    #: survives, matching how evidence is detached.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    retired_reason: Mapped[str | None] = mapped_column(Text)

    subject: Mapped[GraphEntity] = relationship(
        back_populates="outgoing", foreign_keys=[subject_entity_id]
    )
    object: Mapped[GraphEntity] = relationship(foreign_keys=[object_entity_id])


class GraphEvent(Base, UUIDPrimaryKeyMixin):
    """Append-only history for entities and relationships."""

    __tablename__ = "graph_events"
    __table_args__ = (Index("ix_graph_events_target", "target_type", "target_id"),)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    #: "entity" | "relationship"
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    #: created | updated | merged | verified | disputed | retired | conflict_flagged
    action: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    actor_label: Mapped[str | None] = mapped_column(String(320))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    message: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict)
