"""Servers an organization deploys to, and the agent each one runs.

A server is registered over SSH (servers/setup.py): DeployOne connects with a key it
generated (only the public half is shown to the person) or one the person supplied (sealed
at rest), records the host key on first contact and refuses a changed one afterwards,
installs or starts Docker, installs the agent and waits for it to enroll. After that the
control plane never needs SSH again: everything goes through the agent, which only ever
connects out.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, TimestampMixin, new_id

SERVER_STATUSES = ("pending", "connecting", "installing", "ready", "offline", "failed")


class Server(TimestampMixin, Base):
    __tablename__ = "servers"
    __noun__ = "Server"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_servers_org_name"),
        CheckConstraint(
            "status IN ('pending', 'connecting', 'installing', 'ready', 'offline', 'failed')",
            name="ck_servers_status",
        ),
        Index("ix_servers_org_created", "org_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=22)
    username: Mapped[str] = mapped_column(String(64), nullable=False, default="root")
    # "generated": DeployOne made the key pair; "provided": the person pasted a private key.
    key_source: Mapped[str] = mapped_column(String(16), nullable=False, default="generated")
    ssh_private_key_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ssh_public_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Recorded on the first successful connection (trust on first use); every later
    # connection only trusts exactly this key, before authenticating.
    host_key: Mapped[str | None] = mapped_column(Text)
    host_key_fingerprint: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    status_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    os_name: Mapped[str | None] = mapped_column(String(120))
    arch: Mapped[str | None] = mapped_column(String(32))
    docker_version: Mapped[str | None] = mapped_column(String(64))
    labels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # A wildcard DNS name pointing at this server (``*.apps.example.com``): every
    # environment on it gets ``<environment>-<project>.<base_domain>`` automatically.
    base_domain: Mapped[str | None] = mapped_column(String(253))
    # The last agent heartbeat and what it reported (Docker version, containers, load).
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_health: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # The worker running this server's SSH setup, and when it started (a claim older than
    # the setup timeout belongs to a worker that died).
    setup_claimed_by: Mapped[str | None] = mapped_column(String(200))
    setup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    setup_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    setup_log_key: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class ServerAgent(Base):
    """The agent credential for one server. Only hashes are stored: the enrollment token
    (one use, short lived, handed to the installer) and the agent secret (issued at
    enrollment, sent by the agent on every call)."""

    __tablename__ = "server_agents"
    __noun__ = "Agent"
    __table_args__ = (Index("ix_server_agents_secret", "secret_hash", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    server_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("servers.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    enrollment_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    enrollment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    secret_hash: Mapped[str | None] = mapped_column(String(64))
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[str | None] = mapped_column(String(32))
    hostname: Mapped[str | None] = mapped_column(String(253))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
