from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field

from deployone.core.schemas import ApiModel

DeploymentStatus = Literal[
    "queued", "building", "releasing", "live", "failed", "superseded", "rolled_back", "refused"
]
BuildStatus = Literal["queued", "cloning", "building", "pushing", "succeeded", "failed"]


class DeployRequest(ApiModel):
    """Deploy to a development or staging environment. Production refuses this route:
    prepare a confirmation instead (``POST /api/v1/confirmations``)."""

    model_config = ConfigDict(extra="forbid")

    environment_id: uuid.UUID
    ref: str | None = Field(
        None,
        pattern=r"^[A-Za-z0-9._/-]{1,255}$",
        description="Branch or commit; default: the environment's branch",
    )
    build_id: uuid.UUID | None = Field(
        None, description="Release an existing successful build instead of building"
    )


class BuildRequest(ApiModel):
    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID
    environment_id: uuid.UUID | None = Field(None, description="Whose build-time variables to use")
    ref: str | None = Field(None, pattern=r"^[A-Za-z0-9._/-]{1,255}$")


class BuildOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    number: int
    branch: str
    commit_sha: str | None
    commit_message: str
    commit_author: str
    status: BuildStatus
    image_ref: str | None
    image_digest: str | None
    error: str | None
    log_lines: int
    trigger: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_s: float | None


class StepOut(ApiModel):
    op: str
    status: str
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class DeploymentOut(ApiModel):
    id: uuid.UUID
    org_id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    environment_id: uuid.UUID
    environment_name: str
    environment_kind: str
    server_id: uuid.UUID
    server_name: str
    number: int
    kind: Literal["deploy", "rollback"]
    status: DeploymentStatus
    trigger: str
    build: BuildOut
    confirmation_id: uuid.UUID | None
    previous_deployment_id: uuid.UUID | None
    rollback_of_id: uuid.UUID | None
    container_name: str | None
    failure_stage: str | None
    error: str | None
    triggered_by_label: str
    is_current: bool
    can_rollback_to: bool = Field(description="A previous live release of this environment")
    created_at: datetime
    started_at: datetime | None
    live_at: datetime | None
    finished_at: datetime | None
    duration_s: float | None


class DeploymentDetail(DeploymentOut):
    steps: list[StepOut]
    urls: list[str]
