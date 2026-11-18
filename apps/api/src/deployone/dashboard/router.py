from __future__ import annotations

import uuid

from fastapi import APIRouter

from deployone.core.deps import ContainerDep
from deployone.dashboard import service
from deployone.dashboard.schemas import OverviewOut
from deployone.orgs.access import CallerDep

router = APIRouter(tags=["dashboard"])


@router.get(
    "/api/v1/overview",
    response_model=OverviewOut,
    summary="Counts, the 14-day series and recent deployments",
)
async def overview(org_id: uuid.UUID, caller: CallerDep, container: ContainerDep) -> OverviewOut:
    return await service.overview(container, caller.session, await caller.in_org(org_id))
