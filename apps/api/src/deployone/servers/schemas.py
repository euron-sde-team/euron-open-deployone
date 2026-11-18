from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from deployone.core.net import check_host
from deployone.core.schemas import ApiModel

ServerStatus = Literal["pending", "connecting", "installing", "ready", "offline", "failed"]
LABEL = r"^[a-z0-9][a-z0-9._-]{0,31}$"
_LABEL_RE = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN = rf"^(?=.{{1,200}}$)({_LABEL_RE})(\.{_LABEL_RE})+$"


def clean_labels(v: list[str] | None) -> list[str] | None:
    if v is None:
        return None
    out = sorted({label.strip().lower() for label in v if label.strip()})
    for label in out:
        if not re.match(LABEL, label):
            raise ValueError(f"label {label!r}: lower case letters, digits, . _ -")
    return out


def clean_domain(v: str | None) -> str | None:
    if not v:
        return None
    v = v.strip().lower().removeprefix("*.").rstrip(".")
    if not re.match(DOMAIN, v):
        raise ValueError("enter a domain such as apps.example.com")
    return v


class ServerCreate(ApiModel):
    org_id: uuid.UUID
    name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    host: str = Field(min_length=1, max_length=253, description="IP address or DNS name")
    port: int = Field(22, ge=1, le=65535)
    username: str = Field("root", min_length=1, max_length=64, pattern=r"^[a-z_][a-z0-9_.-]*$")
    private_key: str | None = Field(
        None,
        max_length=20_000,
        description="Your own unencrypted private key. Leave empty and DeployOne generates a "
        "key pair; you then add its public key to the server's authorized_keys",
    )
    labels: list[str] = Field(default_factory=list, max_length=20)
    base_domain: str | None = Field(
        None, description="A wildcard DNS name pointing at this server (optional)"
    )

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        return check_host(v)

    _labels = field_validator("labels")(clean_labels)
    _base_domain = field_validator("base_domain")(clean_domain)


class ServerUpdate(ApiModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    labels: list[str] | None = Field(None, max_length=20)
    base_domain: str | None = None

    _labels = field_validator("labels")(clean_labels)
    _base_domain = field_validator("base_domain")(clean_domain)


class AgentOut(ApiModel):
    enrolled: bool
    online: bool
    version: str | None = None
    hostname: str | None = None
    enrolled_at: datetime | None = None
    last_seen_at: datetime | None = None


class ServerOut(ApiModel):
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    host: str
    port: int
    username: str
    key_source: Literal["generated", "provided"]
    ssh_public_key: str = Field(description="Add this to the server's authorized_keys")
    authorize_command: str = Field(description="One line that adds the key on the server")
    host_key_fingerprint: str | None
    status: ServerStatus
    status_detail: str
    os_name: str | None
    arch: str | None
    docker_version: str | None
    labels: list[str]
    base_domain: str | None
    agent: AgentOut
    environments: int = 0
    containers: int | None = None
    last_seen_at: datetime | None
    setup_started_at: datetime | None
    setup_finished_at: datetime | None
    created_at: datetime


class ServerHealth(ApiModel):
    server_id: uuid.UUID
    status: ServerStatus
    agent_online: bool
    checked_live: bool = Field(description="True when this answer came from the agent just now")
    docker: dict[str, Any]
    last_seen_at: datetime | None


class InstallCommand(ApiModel):
    command: str = Field(description="Run as root on the server")
    expires_at: datetime
