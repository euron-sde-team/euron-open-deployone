"""Builds: one commit of a project's repository cloned into a throwaway workspace, built with
a real ``docker build`` on the isolated build daemon, and pushed to the registry. A
successful build is an immutable image (``image_ref`` at ``image_digest``) that any
environment can release; production only ever releases an image that already exists."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, new_id

BUILD_STATUSES = ("queued", "cloning", "building", "pushing", "succeeded", "failed")
ACTIVE_BUILD_STATUSES = ("cloning", "building", "pushing")


class Build(Base):
    __tablename__ = "builds"
    __noun__ = "Build"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'cloning', 'building', 'pushing', 'succeeded', 'failed')",
            name="ck_builds_status",
        ),
        CheckConstraint("trigger IN ('manual', 'webhook')", name="ck_builds_trigger"),
        Index("ix_builds_project_created", "project_id", "created_at"),
        Index("ix_builds_org_created", "org_id", "created_at"),
        Index("ix_builds_queued", "created_at", postgresql_where="status = 'queued'"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # The environment whose build-time variables were passed as build arguments.
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="SET NULL")
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    commit_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    commit_author: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    image_ref: Mapped[str | None] = mapped_column(String(400))
    image_digest: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(Text)
    log_key: Mapped[str | None] = mapped_column(String(255))
    log_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
