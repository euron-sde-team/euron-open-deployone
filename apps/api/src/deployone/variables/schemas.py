from __future__ import annotations

from datetime import datetime

from pydantic import Field

from deployone.core.schemas import ApiModel

ENV_KEY = r"^[A-Za-z_][A-Za-z0-9_]{0,127}$"


class VariableIn(ApiModel):
    key: str = Field(pattern=ENV_KEY)
    value: str = Field(max_length=32_000)
    is_secret: bool = False
    build_time: bool = Field(
        False, description="Also pass it to docker build as a build argument (not for secrets)"
    )


class VariableOut(ApiModel):
    key: str
    value: str | None = Field(description="Null for secrets: their value is never returned")
    is_secret: bool
    build_time: bool
    updated_at: datetime
