"""Custom domains on an environment, and what DeployOne last saw of their certificate.

The certificate itself is issued and renewed by the proxy on the server over ACME (Let's
Encrypt in production). DeployOne asks the agent to probe the live TLS endpoint after
every release and on a schedule, and records the issuer, serial and expiry it saw: a new
serial on the same hostname is a renewal (audited as ``domain.certificate_renewed``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, TimestampMixin, new_id

DOMAIN_STATUSES = ("pending", "issuing", "active", "failed")


class Domain(TimestampMixin, Base):
    __tablename__ = "domains"
    __noun__ = "Domain"
    __table_args__ = (
        # One instance serves a hostname from one place: DNS can only point at one server.
        Index("uq_domains_hostname_lower", text("lower(hostname)"), unique=True),
        Index("ix_domains_environment", "environment_id"),
        CheckConstraint(
            "status IN ('pending', 'issuing', 'active', 'failed')", name="ck_domains_status"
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
    hostname: Mapped[str] = mapped_column(String(253), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    status_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # When the route went live and the proxy started asking the CA (the issuing deadline).
    issuing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cert_issuer: Mapped[str | None] = mapped_column(String(400))
    cert_subject: Mapped[str | None] = mapped_column(String(400))
    cert_serial: Mapped[str | None] = mapped_column(String(80))
    cert_not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cert_not_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cert_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cert_renewals: Mapped[int] = mapped_column(nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
