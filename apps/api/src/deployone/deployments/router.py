from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from deployone.builds import service as builds
from deployone.builds.models import Build
from deployone.core import queue
from deployone.core.deps import ContainerDep
from deployone.core.schemas import Page
from deployone.deployments import service
from deployone.deployments.models import Deployment
from deployone.deployments.schemas import (
    BuildOut,
    BuildRequest,
    DeploymentDetail,
    DeploymentOut,
    DeploymentStatus,
    DeployRequest,
)
from deployone.orgs.access import CallerDep
from deployone.projects.models import Environment, Project
from deployone.projects.service import EnvironmentRepository, ProjectRepository

router = APIRouter(tags=["deployments"])


@router.get(
    "/api/v1/deployments",
    response_model=Page[DeploymentOut],
    summary="Deployment history, newest first",
)
async def list_deployments(
    org_id: uuid.UUID,
    caller: CallerDep,
    project_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    status: DeploymentStatus | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> Page[DeploymentOut]:
    m = await caller.in_org(org_id)
    items, nxt = await service.list_page(
        caller.session,
        m,
        project_id=project_id,
        environment_id=environment_id,
        status=status,
        cursor=cursor,
        limit=limit,
    )
    return Page[DeploymentOut](items=items, next_cursor=nxt)


@router.post(
    "/api/v1/deployments",
    response_model=DeploymentDetail,
    status_code=202,
    summary="Deploy to a development or staging environment (deployers). Production answers 409 "
    "confirmation_required: use /api/v1/confirmations",
)
async def create_deployment(
    body: DeployRequest, caller: CallerDep, container: ContainerDep
) -> DeploymentDetail:
    m = await caller.for_row(Environment, body.environment_id)
    d = await service.request(
        container, caller.session, m, body.environment_id, ref=body.ref, build_id=body.build_id
    )
    return await service.detail(caller.session, m.scope, d.id)


@router.get(
    "/api/v1/deployments/{deployment_id}",
    response_model=DeploymentDetail,
    summary="One deployment with its steps",
)
async def get_deployment(deployment_id: uuid.UUID, caller: CallerDep) -> DeploymentDetail:
    m = await caller.for_row(Deployment, deployment_id)
    return await service.detail(caller.session, m.scope, deployment_id)


@router.post(
    "/api/v1/deployments/{deployment_id}/rollback",
    response_model=DeploymentDetail,
    status_code=202,
    summary=(
        "Restore this earlier release (deployers; production answers 409 confirmation_required)"
    ),
)
async def rollback(
    deployment_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> DeploymentDetail:
    m = await caller.for_row(Deployment, deployment_id)
    d = await service.rollback(container, caller.session, m, deployment_id)
    return await service.detail(caller.session, m.scope, d.id)


@router.get("/api/v1/builds", response_model=list[BuildOut], summary="Recent builds")
async def list_builds(
    org_id: uuid.UUID,
    caller: CallerDep,
    project_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> list[BuildOut]:
    m = await caller.in_org(org_id)
    return await service.builds_page(caller.session, m, project_id, limit)


@router.post(
    "/api/v1/builds",
    response_model=BuildOut,
    status_code=202,
    summary="Build a commit without deploying it (deployers)",
)
async def create_build(body: BuildRequest, caller: CallerDep, container: ContainerDep) -> BuildOut:
    m = await caller.for_row(Project, body.project_id)
    m.require("deployer", "Building")
    project = await ProjectRepository(caller.session, m.scope).require(body.project_id)
    branch = body.ref or "main"
    if body.environment_id:
        env = await EnvironmentRepository(caller.session, m.scope).require(body.environment_id)
        branch = body.ref or env.branch
    b = await builds.create(
        caller.session,
        m.scope,
        project.id,
        branch=branch,
        commit_sha=None,
        trigger="manual",
        triggered_by=m.user_id,
        environment_id=body.environment_id,
    )
    await caller.session.commit()
    await queue.wake(container.redis, queue.WORKER)
    return service.build_out(b, project)


@router.get("/api/v1/builds/{build_id}", response_model=BuildOut, summary="One build")
async def get_build(build_id: uuid.UUID, caller: CallerDep) -> BuildOut:
    m = await caller.for_row(Build, build_id)
    b = await builds.BuildRepository(caller.session, m.scope).require(build_id)
    project = await ProjectRepository(caller.session, m.scope).get(b.project_id)
    return service.build_out(b, project)
