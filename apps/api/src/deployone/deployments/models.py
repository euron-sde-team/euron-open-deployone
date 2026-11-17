"""Deployments: one release of one build to one environment.

Lifecycle: ``queued`` (waiting for the worker, and for its build) -> ``building`` (its
build is running) -> ``releasing`` (the image is being pulled, started and health
checked on the server) -> ``live`` (the proxy points at it), or ``failed`` at any step
without touching the live release (acceptance criterion A6). A newer live release moves
the previous one to ``superseded``; a rollback moves the release it replaced to
``rolled_back``. ``refused`` is a production release that reached the worker without an
executing confirmation (it never runs).

At most one deployment per environment is ``building`` or ``releasing`` at a time: a
partial unique index, so two workers can never release into the same environment at once.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, new_id

DEPLOYMENT_STATUSES = (
    "queued",
    "building",
    "releasing",
    "live",
    "failed",
    "superseded",
    "rolled_back",
    "refused",
)
ACTIVE_DEPLOYMENT_STATUSES = ("building", "releasing")
FINISHED_DEPLOYMENT_STATUSES = ("live", "failed", "superseded", "rolled_back", "refused")


class Deployment(Base):
    __tablename__ = "deployments"
    __noun__ = "Deployment"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'building', 'releasing', 'live', 'failed', 'superseded', "
            "'rolled_back', 'refused')",
            name="ck_deployments_status",
        ),
        CheckConstraint("kind IN ('deploy', 'rollback')", name="ck_deployments_kind"),
        CheckConstraint(
            "trigger IN ('manual', 'webhook', 'confirmation')", name="ck_deployments_trigger"
        ),
        Index(
            "uq_deployments_one_active_per_environment",
            "environment_id",
            unique=True,
            postgresql_where="status IN ('building', 'releasing')",
        ),
        Index("ix_deployments_environment_created", "environment_id", "created_at"),
        Index("ix_deployments_org_created", "org_id", "created_at", "id"),
        Index("ix_deployments_project_created", "project_id", "created_at"),
        Index("ix_deployments_queued", "created_at", postgresql_where="status = 'queued'"),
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
    server_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    build_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("builds.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="deploy")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    # Production releases: the confirmation that authorised exactly this release.
    confirmation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("confirmations.id", ondelete="SET NULL", use_alter=True)
    )
    # The release this one replaced (or tried to), and for a rollback the one it restores.
    previous_deployment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    rollback_of_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    container_name: Mapped[str | None] = mapped_column(String(128))
    container_id: Mapped[str | None] = mapped_column(String(80))
    host_port: Mapped[int | None] = mapped_column(Integer)
    failure_stage: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    triggered_by_label: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    live_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
