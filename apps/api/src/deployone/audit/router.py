from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query

from deployone.audit import service
from deployone.audit.models import AuditLog
from deployone.core.schemas import ApiModel, Page, decode_cursor, encode_cursor
from deployone.orgs.access import CallerDep

router = APIRouter(tags=["audit"])


class AuditEntryOut(ApiModel):
    id: int
    at: datetime
    actor_id: uuid.UUID | None
    actor_email: str | None
    actor_role: str
    action: str
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    ip: str | None
    org_id: uuid.UUID | None
    project_id: uuid.UUID | None


def _page(rows: list[AuditLog], limit: int) -> Page[AuditEntryOut]:
    nxt = encode_cursor(rows[limit - 1].id) if len(rows) > limit else None
    return Page[AuditEntryOut](
        items=[AuditEntryOut.model_validate(r) for r in rows[:limit]], next_cursor=nxt
    )


@router.get(
    "/api/v1/audit",
    response_model=Page[AuditEntryOut],
    summary="The organization's append-only audit log, newest first (admins)",
)
async def audit(
    org_id: uuid.UUID,
    caller: CallerDep,
    action: str | None = Query(None, max_length=64, description="Prefix, e.g. deploy. or server."),
    project_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    target_id: str | None = Query(None, max_length=64),
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> Page[AuditEntryOut]:
    m = await caller.in_org(org_id, "admin")
    raw = decode_cursor(cursor)
    rows = await service.list_entries(
        caller.session,
        org_id=m.org_id,
        limit=limit,
        after_id=int(raw) if raw and raw.isdigit() else None,
        action=action,
        project_id=project_id,
        actor_id=actor_id,
        target_id=target_id,
    )
    return _page(rows, limit)
