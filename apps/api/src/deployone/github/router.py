from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request

from deployone.core.deps import ContainerDep, SessionDep, client_ip
from deployone.core.errors import RateLimitedError
from deployone.core.kv import limit
from deployone.github import service, webhooks
from deployone.github.schemas import FULL_NAME, ConnectionIn, ConnectionOut, GitHubRepoOut
from deployone.orgs.access import CallerDep

router = APIRouter(tags=["github"])


@router.get(
    "/api/v1/github/connection",
    response_model=ConnectionOut,
    summary="Whether the organization connected GitHub",
)
async def get_connection(
    org_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> ConnectionOut:
    return await service.connection_out(container, caller.session, await caller.in_org(org_id))


@router.put(
    "/api/v1/github/connection",
    response_model=ConnectionOut,
    summary="Connect GitHub with a token (admins; sealed at rest)",
)
async def put_connection(
    body: ConnectionIn, caller: CallerDep, container: ContainerDep
) -> ConnectionOut:
    m = await caller.in_org(body.org_id)
    await service.connect(container, caller.session, m, body.token)
    return await service.connection_out(container, caller.session, m)


@router.delete(
    "/api/v1/github/connection", response_model=ConnectionOut, summary="Disconnect GitHub (admins)"
)
async def delete_connection(
    org_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> ConnectionOut:
    m = await caller.in_org(org_id)
    await service.disconnect(container, caller.session, m)
    return await service.connection_out(container, caller.session, m)


@router.get(
    "/api/v1/github/repositories",
    response_model=list[GitHubRepoOut],
    summary="Repositories the token can see (the picker)",
)
async def list_repositories(
    org_id: uuid.UUID, caller: CallerDep, container: ContainerDep
) -> list[GitHubRepoOut]:
    return await service.list_repos(container, caller.session, await caller.in_org(org_id))


@router.get(
    "/api/v1/github/branches", response_model=list[str], summary="Branches of one repository"
)
async def list_branches(
    org_id: uuid.UUID, full_name: str, caller: CallerDep, container: ContainerDep
) -> list[str]:
    import re

    from deployone.core.errors import UnprocessableError

    if not re.match(FULL_NAME, full_name):
        raise UnprocessableError("Use owner/name", code="invalid_repository")
    return await service.branches(container, caller.session, await caller.in_org(org_id), full_name)


@router.post(
    "/api/v1/webhooks/github",
    summary="GitHub push webhook (signature-verified, never deploys production)",
)
async def github_webhook(
    request: Request, container: ContainerDep, session: SessionDep
) -> dict[str, Any]:
    decision = await limit(
        container.kv, f"webhook:{client_ip(request)}", container.settings.webhook_rpm
    )
    if not decision.allowed:
        raise RateLimitedError(
            "Too many webhook deliveries", headers={"retry-after": str(decision.retry_after_s)}
        )
    return await webhooks.handle(
        container,
        session,
        event=request.headers.get("x-github-event", ""),
        delivery=request.headers.get("x-github-delivery", "")[:100],
        signature_header=request.headers.get("x-hub-signature-256", ""),
        body=await request.body(),
    )
