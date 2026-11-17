from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from deployone.core.schemas import ApiModel, Email

MemberRole = Literal["viewer", "deployer", "admin"]


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: Literal["user", "admin"] = Field(description="admin is an instance administrator")
    created_at: datetime


class OrgCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)


class OrgUpdate(ApiModel):
    name: str = Field(min_length=1, max_length=120)


class OrgOut(ApiModel):
    id: uuid.UUID
    name: str
    slug: str
    role: MemberRole = Field(description="Your role in this organization")
    members: int = 0
    servers: int = 0
    projects: int = 0
    created_at: datetime


class MemberAdd(ApiModel):
    """Add a person by email. A new account needs a name and a temporary password."""

    email: Email
    role: MemberRole = "viewer"
    name: str | None = Field(None, min_length=1, max_length=200)
    password: str | None = Field(None, min_length=10, max_length=200)


class MemberUpdate(ApiModel):
    role: MemberRole


class MemberOut(ApiModel):
    user_id: uuid.UUID
    email: str
    name: str
    role: MemberRole
    joined_at: datetime
    last_login_at: datetime | None = None
