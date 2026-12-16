"""Permission-gated storage service.

Every write of SOURCE-DERIVED material goes through this module, and every
such write re-evaluates the owning source's permission ledger first. Storage
is therefore not a side door around the permission gate: a source holding only
``discovery_allowed`` cannot have a document stored for it, whatever the
caller asks for.

The gate is the same one the rest of the platform uses
(:func:`app.services.sources.check_capability`), so a status change takes
effect immediately rather than being cached as a boolean on an object.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.collectors.permissions import Capability, PermissionDecision
from app.database.models import KnowledgeSource, User
from app.services import audit
from app.services.sources import check_capability
from app.storage.base import (
    SignedUrl,
    StorageBackend,
    StoredObject,
    validate_key,
)
from app.storage.buckets import Bucket, policy_for


class StoragePermissionError(PermissionError):
    """Raised when a storage operation is refused by the permission gate."""

    def __init__(self, bucket: Bucket, decision: PermissionDecision) -> None:
        self.bucket = bucket
        self.decision = decision
        super().__init__(
            f"Storing an object in {bucket.value!r} requires "
            f"{decision.capability.value!r}, which the source does not hold: "
            f"{decision.reason}"
        )


@dataclass(frozen=True)
class StorageWrite:
    """The outcome of a permitted write."""

    object: StoredObject
    bucket: Bucket
    capability: Capability | None


def source_object_key(
    source: KnowledgeSource, *, kind: str, name: str
) -> str:
    """Build a stable, collision-free key namespaced by source.

    Keys are prefixed with the source id so one source's material can be
    listed, audited or removed without touching another's.
    """
    key = f"sources/{source.id}/{kind}/{name}"
    return validate_key(key)


class StorageService:
    """Facade combining the permission gate with a storage backend."""

    def __init__(self, backend: StorageBackend) -> None:
        self.backend = backend

    # --- gate ------------------------------------------------------------

    def check(
        self, db: Session, bucket: Bucket, source: KnowledgeSource | None
    ) -> PermissionDecision | None:
        """Evaluate the bucket's required capability against ``source``.

        Returns ``None`` when the bucket holds platform-owned material and no
        source permission applies. Raises when a capability is required and
        the source does not hold it.
        """
        required = policy_for(bucket).required_capability
        if required is None:
            return None
        if source is None:
            raise ValueError(
                f"Bucket {bucket.value!r} holds source-derived material, so a "
                "source must be supplied for the permission check"
            )
        decision = check_capability(db, source, required)
        if not decision.allowed:
            raise StoragePermissionError(bucket, decision)
        return decision

    # --- operations ------------------------------------------------------

    def put_source_object(
        self,
        db: Session,
        *,
        bucket: Bucket,
        source: KnowledgeSource,
        key: str,
        data: bytes,
        content_type: str,
        actor: audit.Actor | User | None = None,
        upsert: bool = False,
    ) -> StorageWrite:
        """Store an object belonging to ``source``, if permission allows.

        The permission check happens BEFORE any bytes are sent, and a refusal
        is audited so an attempt to store unauthorised material is visible.
        """
        required = policy_for(bucket).required_capability
        try:
            self.check(db, bucket, source)
        except StoragePermissionError as exc:
            audit.record(
                db,
                action="storage.blocked",
                actor=actor,
                actor_default=audit.system_actor("storage"),
                entity_type="knowledge_source",
                entity_id=source.id,
                summary=(
                    f"Refused to store {key!r} in {bucket.value}: "
                    f"{exc.decision.reason}"
                ),
                payload={
                    "bucket": bucket.value,
                    "key": key,
                    "required_capability": exc.decision.capability.value,
                    "permission_status": exc.decision.status.value,
                },
                outcome="blocked",
            )
            raise

        stored = self.backend.upload(
            bucket, key, data, content_type=content_type, upsert=upsert
        )
        audit.record(
            db,
            action="storage.object_stored",
            actor=actor,
            actor_default=audit.system_actor("storage"),
            entity_type="knowledge_source",
            entity_id=source.id,
            summary=f"Stored {key!r} in {bucket.value} ({stored.size} bytes)",
            payload={
                "bucket": bucket.value,
                "key": key,
                "size": stored.size,
                "content_type": stored.content_type,
                "checksum_sha256": stored.checksum_sha256,
                "capability": required.value if required else None,
            },
        )
        return StorageWrite(object=stored, bucket=bucket, capability=required)

    def put_platform_object(
        self,
        db: Session,
        *,
        bucket: Bucket,
        key: str,
        data: bytes,
        content_type: str,
        actor: audit.Actor | User | None = None,
        upsert: bool = False,
    ) -> StorageWrite:
        """Store platform-owned material (no third-party source involved)."""
        if policy_for(bucket).required_capability is not None:
            raise ValueError(
                f"Bucket {bucket.value!r} holds source-derived material; use "
                "put_source_object so the permission gate is applied"
            )
        stored = self.backend.upload(
            bucket, key, data, content_type=content_type, upsert=upsert
        )
        audit.record(
            db,
            action="storage.object_stored",
            actor=actor,
            actor_default=audit.system_actor("storage"),
            entity_type="storage_object",
            summary=f"Stored {key!r} in {bucket.value} ({stored.size} bytes)",
            payload={"bucket": bucket.value, "key": key, "size": stored.size},
        )
        return StorageWrite(object=stored, bucket=bucket, capability=None)

    def get(self, bucket: Bucket, key: str) -> bytes:
        """Read an object. Reads are backend-only and always authenticated."""
        return self.backend.download(bucket, key)

    def signed_url(
        self, bucket: Bucket, key: str, *, expires_in_seconds: int = 300
    ) -> SignedUrl:
        return self.backend.signed_url(
            bucket, key, expires_in_seconds=expires_in_seconds
        )

    def list_for_source(
        self, bucket: Bucket, source_id: uuid.UUID, limit: int = 100
    ) -> list[StoredObject]:
        return self.backend.list(bucket, prefix=f"sources/{source_id}/", limit=limit)

    def delete(
        self,
        db: Session,
        *,
        bucket: Bucket,
        key: str,
        actor: audit.Actor | User | None = None,
    ) -> None:
        self.backend.delete(bucket, key)
        audit.record(
            db,
            action="storage.object_deleted",
            actor=actor,
            actor_default=audit.system_actor("storage"),
            entity_type="storage_object",
            summary=f"Deleted {key!r} from {bucket.value}",
            payload={"bucket": bucket.value, "key": key},
        )
