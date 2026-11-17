"""Instance-level state: worker heartbeats (each ``deployone worker`` process records that it
is alive on every loop) and installation keys (the Ed25519 key that signs every operation
sent to a server agent)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, LargeBinary, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    # Totals since the process started: loops, builds, releases, failures.
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class SystemKey(Base):
    """One row per installation key. The private half is sealed (KeySealer, context bound
    to the key name); the public half is pinned by every agent at enrollment."""

    __tablename__ = "system_keys"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    private_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
