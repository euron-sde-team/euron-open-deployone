from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from deployone.core.schemas import ApiModel


class DomainCreate(ApiModel):
    environment_id: uuid.UUID
    hostname: str = Field(min_length=3, max_length=253)


class DomainOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    environment_id: uuid.UUID
    environment_name: str
    hostname: str
    url: str
    status: Literal["pending", "issuing", "active", "failed"]
    status_detail: str
    cert_issuer: str | None
    cert_subject: str | None
    cert_serial: str | None
    cert_not_before: datetime | None
    cert_not_after: datetime | None
    cert_checked_at: datetime | None
    cert_renewals: int
    created_at: datetime
