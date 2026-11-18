from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from deployone.agents import service as agents
from deployone.core.deps import ContainerDep
from deployone.core.scope import OrgScope
from deployone.deployments.models import Deployment
from deployone.github import service as github
from deployone.github.schemas import RepositoryConnect
from deployone.orgs.access import CallerDep
from deployone.projects import service
from deployone.projects.models import Environment, Project
from deployone.projects.schemas import (
    EnvironmentCreate,
    EnvironmentOut,
    EnvironmentUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
)
from deployone.variables import service as variables
from deployone.variables.schemas import VariableIn, VariableOut

router = APIRouter(tags=["projects"])


async def _cleanup(
    container: ContainerDep,
    caller: CallerDep,
    scope: OrgScope,
    server_id: uuid.UUID,
    route: str,
    names: list[str],
) -> None:
    """Best effort: remove a deleted environment's route and containers from its server."""
    await agents.enqueue(
        container, caller.session, scope, server_id, "proxy.unroute", {"route_id": route}
    )
    for name in names:
        await agents.enqueue(
            container, caller.session, scope, server_id, "container.remove", {"name": name}
        )


async def _containers(
    caller: CallerDep, scope: OrgScope, env_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    from sqlalchemy import select

    rows = await caller.session.execute(
        select(Deployment.environment_id, Deployment.container_name).where(
            Deployment.org_id == scope.org_id,
            Deployment.environment_id.in_(env_ids),
            Deployment.container_name.is_not(None),
            Deployment.status.in_(("live", "superseded", "rolled_back")),
        )
    )
    out: dict[uuid.UUID, list[str]] = {}
    for env_id, name in rows.all():
        out.setdefault(env_id, []).append(str(name))
    return out


@router.get(
    "/api/v1/projects",
    response_model=list[ProjectOut],
    summary="The organization's projects with their environments",
)
async def list_projects(org_id: uuid.UUID, caller: CallerDep) -> list[ProjectOut]:
    return await service.list_out(caller.session, await caller.in_org(org_id))


@router.post(
    "/api/v1/projects",
    response_model=ProjectOut,
    status_code=201,
    summary="Create a project (admins)",
)
async def create_project(body: ProjectCreate, caller: CallerDep) -> ProjectOut:
    m = await caller.in_org(body.org_id)
    p = await service.create(caller.session, m, body)
    return await service.get_out(caller.session, m.scope, p.id)


@router.get("/api/v1/projects/{project_id}", response_model=ProjectOut, summary="One project")
async def get_project(project_id: uuid.UUID, caller: CallerDep) -> ProjectOut:
    m = await caller.for_row(Project, project_id)
    return await service.get_out(caller.session, m.scope, project_id)


@router.patch(
    "/api/v1/projects/{project_id}",
    response_model=ProjectOut,
    summary="Rename or describe (admins)",
)
async def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, caller: CallerDep
) -> ProjectOut:
    m = await caller.for_row(Project, project_id)
    await service.update(caller.session, m, project_id, body)
    return await service.get_out(caller.session, m.scope, project_id)


@router.delete(
    "/api/v1/projects/{project_id}",
    status_code=204,
    summary="Delete a project and stop its releases (admins)",
)
async def delete_project(
    project_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> Response:
    m = await caller.for_row(Project, project_id)
    envs = await service.EnvironmentRepository(caller.session, m.scope).all(
        Environment.project_id == project_id
    )
    names = await _containers(caller, m.scope, [e.id for e in envs])
    routes = await service.delete(caller.session, m, project_id)
    for env, (server_id, route) in zip(envs, routes, strict=True):
        await _cleanup(container, caller, m.scope, server_id, route, names.get(env.id, []))
    return Response(status_code=204)


@router.post(
    "/api/v1/projects/{project_id}/repository",
    response_model=ProjectOut,
    summary="Connect a GitHub repository and create its push webhook (admins)",
)
async def connect_repository(
    project_id: uuid.UUID, body: RepositoryConnect, caller: CallerDep, container: ContainerDep
) -> ProjectOut:
    m = await caller.for_row(Project, project_id)
    await github.connect_repository(container, caller.session, m, project_id, body)
    return await service.get_out(caller.session, m.scope, project_id)


@router.delete(
    "/api/v1/projects/{project_id}/repository",
    response_model=ProjectOut,
    summary="Disconnect the repository (admins)",
)
async def disconnect_repository(
    project_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> ProjectOut:
    m = await caller.for_row(Project, project_id)
    await github.disconnect_repository(container, caller.session, m, project_id)
    return await service.get_out(caller.session, m.scope, project_id)


async def _env_out(caller: CallerDep, scope: OrgScope, env_id: uuid.UUID) -> EnvironmentOut:
    env = await service.EnvironmentRepository(caller.session, scope).require(env_id)
    project = await service.get_out(caller.session, scope, env.project_id)
    return next(e for e in project.environments if e.id == env_id)


@router.post(
    "/api/v1/projects/{project_id}/environments",
    response_model=EnvironmentOut,
    status_code=201,
    summary="Add an environment on a server (admins; production never auto-deploys)",
)
async def create_environment(
    project_id: uuid.UUID, body: EnvironmentCreate, caller: CallerDep
) -> EnvironmentOut:
    m = await caller.for_row(Project, project_id)
    env = await service.create_environment(caller.session, m, project_id, body)
    return await _env_out(caller, m.scope, env.id)


@router.get(
    "/api/v1/environments/{environment_id}",
    response_model=EnvironmentOut,
    summary="One environment",
)
async def get_environment(environment_id: uuid.UUID, caller: CallerDep) -> EnvironmentOut:
    m = await caller.for_row(Environment, environment_id)
    return await _env_out(caller, m.scope, environment_id)


@router.patch(
    "/api/v1/environments/{environment_id}",
    response_model=EnvironmentOut,
    summary="Change an environment (admins)",
)
async def update_environment(
    environment_id: uuid.UUID, body: EnvironmentUpdate, caller: CallerDep
) -> EnvironmentOut:
    m = await caller.for_row(Environment, environment_id)
    env = await service.EnvironmentRepository(caller.session, m.scope).require(environment_id)
    await service.update_environment(caller.session, m, env, body)
    return await _env_out(caller, m.scope, environment_id)


@router.delete(
    "/api/v1/environments/{environment_id}",
    status_code=204,
    summary="Delete an environment and stop its release (admins)",
)
async def delete_environment(
    environment_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> Response:
    m = await caller.for_row(Environment, environment_id)
    env = await service.EnvironmentRepository(caller.session, m.scope).require(environment_id)
    names = (await _containers(caller, m.scope, [env.id])).get(env.id, [])
    server_id, route = await service.delete_environment(caller.session, m, env)
    await _cleanup(container, caller, m.scope, server_id, route, names)
    return Response(status_code=204)


@router.get(
    "/api/v1/environments/{environment_id}/variables",
    response_model=list[VariableOut],
    summary="Variables and secrets (secret values are never returned)",
)
async def list_variables(
    environment_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> list[VariableOut]:
    m = await caller.for_row(Environment, environment_id)
    env = await service.EnvironmentRepository(caller.session, m.scope).require(environment_id)
    return await variables.list_out(container, caller.session, m.scope, env)


@router.put(
    "/api/v1/environments/{environment_id}/variables",
    response_model=list[VariableOut],
    summary=(
        "Set a variable or secret (deployers; admins for production). Applies on the next release"
    ),
)
async def set_variable(
    environment_id: uuid.UUID, body: VariableIn, caller: CallerDep, container: ContainerDep
) -> list[VariableOut]:
    m = await caller.for_row(Environment, environment_id)
    env = await service.EnvironmentRepository(caller.session, m.scope).require(environment_id)
    await variables.upsert(container, caller.session, m, env, body)
    return await variables.list_out(container, caller.session, m.scope, env)


@router.delete(
    "/api/v1/environments/{environment_id}/variables/{key}",
    response_model=list[VariableOut],
    summary="Remove a variable or secret",
)
async def delete_variable(
    environment_id: uuid.UUID, key: str, caller: CallerDep, container: ContainerDep
) -> list[VariableOut]:
    m = await caller.for_row(Environment, environment_id)
    env = await service.EnvironmentRepository(caller.session, m.scope).require(environment_id)
    await variables.remove(caller.session, m, env, key)
    return await variables.list_out(container, caller.session, m.scope, env)
