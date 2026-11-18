from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field

from deployone.core.schemas import ApiModel

ConfirmationKind = Literal["deploy", "rollback"]
ConfirmationStatus = Literal["pending", "executing", "executed", "failed", "cancelled", "expired"]


class ConfirmationCreate(ApiModel):
    """Prepare a production release. Nothing runs: the response describes exactly what
    would, with a one-time token and the digest to send back to ``/begin``."""

    model_config = ConfigDict(extra="forbid")

    kind: ConfirmationKind
    environment_id: uuid.UUID
    build_id: uuid.UUID | None = Field(None, description="deploy: the successful build to release")
    deployment_id: uuid.UUID | None = Field(
        None, description="rollback: the earlier release to restore"
    )


class ConfirmationOut(ApiModel):
    id: uuid.UUID
    kind: ConfirmationKind
    status: ConfirmationStatus
    project_id: uuid.UUID
    environment_id: uuid.UUID
    build_id: uuid.UUID
    summary: str
    payload: dict[str, Any] = Field(description="Exactly what will run")
    digest: str = Field(description="SHA-256 of the canonical payload; send it back to confirm")
    deployment_id: uuid.UUID | None
    requested_by: uuid.UUID | None
    requested_by_label: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None
    executed_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    yours: bool = Field(False, description="True when you prepared it (only you can confirm it)")


class ConfirmationCreated(ConfirmationOut):
    confirm_token: str = Field(
        description="One-time token for the begin call. Returned only here, never again"
    )


class BeginIn(ApiModel):
    model_config = ConfigDict(extra="forbid")

    confirm_token: str = Field(min_length=8, max_length=200)
    digest: str = Field(
        min_length=64, max_length=64, description="The digest shown with the release"
    )
