from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from deployone.core.schemas import ApiModel

EnvironmentKind = Literal["development", "staging", "production"]
ENV_NAME = r"^[a-z][a-z0-9-]{0,30}$"
BRANCH = r"^[A-Za-z0-9._/-]{1,255}$"


class ProjectCreate(ApiModel):
    org_id: uuid.UUID
    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=2000)


class ProjectUpdate(ApiModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)


class EnvironmentCreate(ApiModel):
    name: str = Field(pattern=ENV_NAME)
    kind: EnvironmentKind
    branch: str = Field("main", pattern=BRANCH)
    server_id: uuid.UUID
    container_port: int = Field(8080, ge=1, le=65535)
    health_path: str = Field("/", max_length=255, pattern=r"^/[^\s]*$")
    auto_deploy: bool = Field(
        False, description="Deploy on every push to the branch. Refused for production"
    )


class EnvironmentUpdate(ApiModel):
    branch: str | None = Field(None, pattern=BRANCH)
    server_id: uuid.UUID | None = None
    container_port: int | None = Field(None, ge=1, le=65535)
    health_path: str | None = Field(None, max_length=255, pattern=r"^/[^\s]*$")
    auto_deploy: bool | None = None


class RepositoryOut(ApiModel):
    full_name: str
    html_url: str
    default_branch: str
    private: bool
    dockerfile_path: str
    build_context: str
    webhook_active: bool
    webhook_error: str | None


class ReleaseSummary(ApiModel):
    deployment_id: uuid.UUID
    number: int
    status: str
    build_number: int
    commit_sha: str | None
    commit_message: str
    image_digest: str | None
    live_at: datetime | None


class ServerRef(ApiModel):
    id: uuid.UUID
    name: str
    status: str


class EnvironmentOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    kind: EnvironmentKind
    branch: str
    server: ServerRef
    container_port: int
    health_path: str
    auto_deploy: bool
    hostname: str | None
    urls: list[str] = Field(description="The generated hostname and every attached domain")
    current: ReleaseSummary | None
    last_deployment_status: str | None = None
    domains: int = 0
    variables: int = 0
    requires_confirmation: bool = Field(description="Production: every release is confirmed twice")


class ProjectOut(ApiModel):
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    slug: str
    description: str
    repository: RepositoryOut | None
    environments: list[EnvironmentOut]
    created_at: datetime
