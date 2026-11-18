from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from deployone.core.deps import ContainerDep
from deployone.orgs.access import CallerDep
from deployone.servers import service
from deployone.servers.models import Server
from deployone.servers.schemas import (
    InstallCommand,
    ServerCreate,
    ServerHealth,
    ServerOut,
    ServerUpdate,
)

router = APIRouter(prefix="/api/v1/servers", tags=["servers"])


@router.get("", response_model=list[ServerOut], summary="The organization's servers")
async def list_servers(
    org_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> list[ServerOut]:
    m = await caller.in_org(org_id)
    return await service.list_out(container, caller.session, m)


@router.post(
    "",
    response_model=ServerOut,
    status_code=201,
    summary="Register a server (admins). Then authorize its public key and call /setup",
)
async def create_server(
    body: ServerCreate, caller: CallerDep, container: ContainerDep
) -> ServerOut:
    m = await caller.in_org(body.org_id)
    s = await service.create(container, caller.session, m, body)
    return await service.get_out(container, caller.session, m, s.id)


@router.get("/{server_id}", response_model=ServerOut, summary="One server")
async def get_server(server_id: uuid.UUID, caller: CallerDep, container: ContainerDep) -> ServerOut:
    m = await caller.for_row(Server, server_id)
    return await service.get_out(container, caller.session, m, server_id)


@router.patch("/{server_id}", response_model=ServerOut, summary="Rename, relabel (admins)")
async def update_server(
    server_id: uuid.UUID, body: ServerUpdate, caller: CallerDep, container: ContainerDep
) -> ServerOut:
    m = await caller.for_row(Server, server_id)
    await service.update(caller.session, m, server_id, body)
    return await service.get_out(container, caller.session, m, server_id)


@router.post(
    "/{server_id}/setup",
    response_model=ServerOut,
    status_code=202,
    summary="Verify SSH, install or start Docker, install the agent (admins; runs in the worker)",
)
async def setup_server(
    server_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> ServerOut:
    m = await caller.for_row(Server, server_id)
    await service.start_setup(container, caller.session, m, server_id)
    return await service.get_out(container, caller.session, m, server_id)


@router.post(
    "/{server_id}/install-command",
    response_model=InstallCommand,
    summary="A one-line agent install command to run as root on the server (admins)",
)
async def install_command(
    server_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> InstallCommand:
    m = await caller.for_row(Server, server_id)
    return await service.install_command(container, caller.session, m, server_id)


@router.get("/{server_id}/health", response_model=ServerHealth, summary="Agent and Docker health")
async def server_health(
    server_id: uuid.UUID,
    caller: CallerDep,
    container: ContainerDep,
    live: bool = Query(False, description="Ask the agent now instead of the last heartbeat"),
) -> ServerHealth:
    m = await caller.for_row(Server, server_id)
    return await service.health(container, caller.session, m, server_id, live=live)


@router.delete("/{server_id}", status_code=204, summary="Remove a server (admins)")
async def delete_server(
    server_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> Response:
    m = await caller.for_row(Server, server_id)
    await service.delete(container, caller.session, m, server_id)
    return Response(status_code=204)
