from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from deployone.core.deps import ContainerDep
from deployone.domains import service
from deployone.domains.models import Domain
from deployone.domains.schemas import DomainCreate, DomainOut
from deployone.orgs.access import CallerDep
from deployone.projects.models import Environment
from deployone.projects.service import EnvironmentRepository

router = APIRouter(prefix="/api/v1/domains", tags=["domains"])


@router.get("", response_model=list[DomainOut], summary="Custom domains and their certificates")
async def list_domains(
    org_id: uuid.UUID, caller: CallerDep, project_id: uuid.UUID | None = None
) -> list[DomainOut]:
    m = await caller.in_org(org_id)
    return await service.list_out(caller.session, m, project_id)


@router.post(
    "",
    response_model=DomainOut,
    status_code=201,
    summary="Attach a domain (certificate issued automatically over ACME)",
)
async def attach(body: DomainCreate, caller: CallerDep, container: ContainerDep) -> DomainOut:
    m = await caller.for_row(Environment, body.environment_id)
    d = await service.attach(container, caller.session, m, body.environment_id, body.hostname)
    env = await EnvironmentRepository(caller.session, m.scope).get(d.environment_id)
    return service.to_out(d, env)


@router.delete("/{domain_id}", status_code=204, summary="Detach a domain")
async def detach(domain_id: uuid.UUID, caller: CallerDep, container: ContainerDep) -> Response:
    m = await caller.for_row(Domain, domain_id)
    await service.detach(container, caller.session, m, domain_id)
    return Response(status_code=204)
