"""Environment variables and secrets, per environment (acceptance criterion A8).

Every value is sealed at rest, plain variables included (a connection string without a
password is still worth keeping off a database dump). Secrets differ in three ways: their
value is never returned by the API, they are only ever injected at run time (never as a
build argument, which would bake them into image history), and every line of build and
runtime log is redacted against them before it is stored or streamed.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from deployone.core.db import Base, TimestampMixin, new_id


class EnvironmentVariable(TimestampMixin, Base):
    __tablename__ = "environment_variables"
    __noun__ = "Variable"
    __table_args__ = (
        UniqueConstraint("environment_id", "key", name="uq_environment_variables_key"),
        CheckConstraint(
            "NOT (is_secret AND build_time)", name="ck_environment_variables_secret_not_build"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Passed to ``docker build`` as a build argument as well (plain variables only).
    build_time: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
