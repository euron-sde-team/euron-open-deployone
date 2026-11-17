"""Pending confirmations: the second, separate step every production release passes before
the worker may start it (acceptance criterion A3). Adapted from DBPilot's confirmations:
the same shape, with ``payload`` describing the release (image, tag, digest, environment,
target server, configuration version) instead of SQL statements."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, new_id

CONFIRMATION_KINDS = ("deploy", "rollback")
CONFIRMATION_STATUSES = ("pending", "executing", "executed", "failed", "cancelled", "expired")


class Confirmation(Base):
    __tablename__ = "confirmations"
    __noun__ = "Confirmation"
    __table_args__ = (
        CheckConstraint("kind IN ('deploy', 'rollback')", name="ck_confirmations_kind"),
        CheckConstraint(
            "status IN ('pending', 'executing', 'executed', 'failed', 'cancelled', 'expired')",
            name="ck_confirmations_status",
        ),
        Index("ix_confirmations_org_created", "org_id", "created_at", "id"),
        Index("ix_confirmations_environment_created", "environment_id", "created_at"),
        # The worker's expiry sweep and the dashboards' pending counts.
        Index(
            "ix_confirmations_pending",
            "expires_at",
            postgresql_where="status = 'pending'",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    build_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("builds.id", ondelete="CASCADE"), nullable=False
    )
    # Rollbacks: the earlier release being restored.
    rollback_of_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    requested_by_label: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    # Only the hash of the one-time token is stored.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # SHA-256 of the canonical JSON of exactly what will run (``payload``).
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # The production deployment the confirmation created (set when it is confirmed).
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
