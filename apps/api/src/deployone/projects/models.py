"""Projects (one application, one GitHub repository) and their environments.

An environment binds a project to one server with its own branch, variables, domains and
live release. Its ``kind`` matters: a ``production`` environment cannot auto-deploy from a
webhook (a database CHECK constraint, not only an API rule) and every release to it goes
through the two-step confirmation (confirmations/service.py).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, TimestampMixin, new_id

ENVIRONMENT_KINDS = ("development", "staging", "production")


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __noun__ = "Project"
    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_projects_org_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(48), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Per-project counters behind the human-friendly build and deployment numbers.
    next_build_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    next_deployment_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class Environment(TimestampMixin, Base):
    __tablename__ = "environments"
    __noun__ = "Environment"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_environments_project_name"),
        CheckConstraint(
            "kind IN ('development', 'staging', 'production')", name="ck_environments_kind"
        ),
        # A production environment never deploys on a webhook: a person confirms each
        # release (acceptance criterion A3).
        CheckConstraint(
            "kind <> 'production' OR auto_deploy = false",
            name="ck_environments_no_auto_deploy_to_production",
        ),
        CheckConstraint(
            "container_port BETWEEN 1 AND 65535", name="ck_environments_container_port"
        ),
        Index("ix_environments_server", "server_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    branch: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    server_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("servers.id", ondelete="RESTRICT"), nullable=False
    )
    container_port: Mapped[int] = mapped_column(Integer, nullable=False, default=8080)
    health_path: Mapped[str] = mapped_column(String(255), nullable=False, default="/")
    auto_deploy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The hostname every environment on a server with a base domain gets automatically.
    hostname: Mapped[str | None] = mapped_column(String(253))
    current_deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deployments.id", ondelete="SET NULL", use_alter=True),
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
