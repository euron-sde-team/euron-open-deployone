from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from deployone.confirmations import service
from deployone.confirmations.models import Confirmation
from deployone.confirmations.schemas import (
    BeginIn,
    ConfirmationCreate,
    ConfirmationCreated,
    ConfirmationOut,
    ConfirmationStatus,
)
from deployone.core.deps import ContainerDep
from deployone.core.schemas import Page
from deployone.orgs.access import CallerDep
from deployone.projects.models import Environment

router = APIRouter(prefix="/api/v1/confirmations", tags=["confirmations"])


@router.get(
    "",
    response_model=Page[ConfirmationOut],
    summary="Production releases awaiting (or past) confirmation",
)
async def list_confirmations(
    org_id: uuid.UUID,
    caller: CallerDep,
    status: ConfirmationStatus | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> Page[ConfirmationOut]:
    m = await caller.in_org(org_id)
    rows, nxt = await service.list_page(
        caller.session, m, status=status, cursor=cursor, limit=limit
    )
    return Page[ConfirmationOut](
        items=[service.to_out(c, m.user_id) for c in rows], next_cursor=nxt
    )


@router.post(
    "",
    response_model=ConfirmationCreated,
    status_code=201,
    summary="Step one: describe a production release exactly (admins). Nothing runs yet",
)
async def create_confirmation(
    body: ConfirmationCreate, caller: CallerDep, container: ContainerDep
) -> ConfirmationCreated:
    m = await caller.for_row(Environment, body.environment_id)
    c, token = await service.create(container, caller.session, m, body)
    return ConfirmationCreated(**service.to_out(c, m.user_id).model_dump(), confirm_token=token)


@router.get("/{confirmation_id}", response_model=ConfirmationOut, summary="One confirmation")
async def get_confirmation(confirmation_id: uuid.UUID, caller: CallerDep) -> ConfirmationOut:
    m = await caller.for_row(Confirmation, confirmation_id)
    c = await service.ConfirmationRepository(caller.session, m.scope).require(confirmation_id)
    return service.to_out(c, m.user_id)


@router.post(
    "/{confirmation_id}/begin",
    response_model=ConfirmationOut,
    summary="Step two: the same person confirms with the one-time token and the digest. The "
    "audit entry is committed and the production deployment created in one transaction",
)
async def begin(
    confirmation_id: uuid.UUID, body: BeginIn, caller: CallerDep, container: ContainerDep
) -> ConfirmationOut:
    m = await caller.for_row(Confirmation, confirmation_id)
    c = await service.begin(
        container, caller.session, m, confirmation_id, body.confirm_token, body.digest
    )
    return service.to_out(c, m.user_id)


@router.post(
    "/{confirmation_id}/cancel",
    response_model=ConfirmationOut,
    summary="Cancel a pending confirmation",
)
async def cancel(confirmation_id: uuid.UUID, caller: CallerDep) -> ConfirmationOut:
    m = await caller.for_row(Confirmation, confirmation_id)
    c = await service.cancel(caller.session, m, confirmation_id)
    return service.to_out(c, m.user_id)
