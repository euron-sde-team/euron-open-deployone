from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from deployone.core.schemas import ApiModel

FULL_NAME = r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$"


class ConnectionIn(ApiModel):
    org_id: uuid.UUID
    token: str = Field(min_length=10, max_length=400)


class ConnectionOut(ApiModel):
    connected: bool
    login: str | None = None
    token_hint: str | None = Field(None, description="The token's last four characters")
    connected_at: datetime | None = None
    api_url: str


class GitHubRepoOut(ApiModel):
    full_name: str
    html_url: str
    default_branch: str
    private: bool
    description: str
    pushed_at: str | None
    can_create_webhook: bool


class RepositoryConnect(ApiModel):
    full_name: str = Field(pattern=FULL_NAME)
    dockerfile_path: str = Field("Dockerfile", max_length=255, pattern=r"^[^\s]+$")
    build_context: str = Field(".", max_length=255, pattern=r"^[^\s]+$")
