"""The organization's GitHub connection and the repository each project builds from."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, TimestampMixin, new_id


class GitHubConnection(TimestampMixin, Base):
    """A GitHub token (fine-grained, or classic with ``repo`` and ``admin:repo_hook``),
    sealed at rest. One per organization; only its last four characters are ever shown."""

    __tablename__ = "github_connections"
    __noun__ = "GitHub connection"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    login: Mapped[str] = mapped_column(String(120), nullable=False)
    token_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class Repository(TimestampMixin, Base):
    __tablename__ = "repositories"
    __noun__ = "Repository"
    # Webhook deliveries find candidate repositories by name before the signature check.
    __table_args__ = (Index("ix_repositories_full_name", "full_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="github")
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    clone_url: Mapped[str] = mapped_column(Text, nullable=False)
    html_url: Mapped[str] = mapped_column(Text, nullable=False)
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dockerfile_path: Mapped[str] = mapped_column(String(255), nullable=False, default="Dockerfile")
    build_context: Mapped[str] = mapped_column(String(255), nullable=False, default=".")
    # The push webhook DeployOne created on the repository, and its signing secret.
    webhook_id: Mapped[str | None] = mapped_column(String(64))
    webhook_secret_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    webhook_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
