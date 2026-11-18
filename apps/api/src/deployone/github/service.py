"""GitHub: the organization's token (sealed), the repository picker, and connecting a
project to a repository, with a push webhook DeployOne creates and signs."""

from __future__ import annotations

import contextlib
import secrets
import uuid

import orjson
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import record
from deployone.core.container import Container
from deployone.core.errors import AppError, ConflictError
from deployone.core.kv import cache_delete, cache_get, cache_set
from deployone.core.scope import OrgScope, ScopedRepository
from deployone.github.client import GitHubClient, GitHubRepo
from deployone.github.models import GitHubConnection, Repository
from deployone.github.schemas import ConnectionOut, GitHubRepoOut, RepositoryConnect
from deployone.orgs.access import Member
from deployone.projects.service import ProjectRepository


class ConnectionRepository(ScopedRepository[GitHubConnection]):
    model = GitHubConnection
    noun = "GitHub connection"

    async def current(self) -> GitHubConnection | None:
        return await self.session.scalar(self.select())


class RepositoryRepository(ScopedRepository[Repository]):
    model = Repository
    noun = "Repository"

    async def for_project(self, project_id: uuid.UUID) -> Repository | None:
        return await self.session.scalar(self.select(Repository.project_id == project_id))


def token_context(c: GitHubConnection) -> str:
    return f"github_token:{c.org_id}"


def webhook_context(r: Repository) -> str:
    return f"webhook_secret:{r.id}"


async def token_for(container: Container, session: AsyncSession, scope: OrgScope) -> str | None:
    c = await ConnectionRepository(session, scope).current()
    return await container.sealer.open(c.token_sealed, token_context(c)) if c else None


async def client_for(container: Container, session: AsyncSession, scope: OrgScope) -> GitHubClient:
    return GitHubClient(
        container.http,
        container.settings.github_api_url,
        await token_for(container, session, scope),
    )


async def connection_out(container: Container, session: AsyncSession, m: Member) -> ConnectionOut:
    c = await ConnectionRepository(session, m.scope).current()
    return ConnectionOut(
        connected=c is not None,
        login=c.login if c else None,
        token_hint=c.token_hint if c else None,
        connected_at=c.updated_at if c else None,
        api_url=container.settings.github_api_url,
    )


async def connect(container: Container, session: AsyncSession, m: Member, token: str) -> None:
    m.require("admin", "Connecting GitHub")
    login = await GitHubClient(container.http, container.settings.github_api_url, token).user()
    repo = ConnectionRepository(session, m.scope)
    c = await repo.current() or repo.add(GitHubConnection(id=uuid.uuid4()))
    c.login = login
    c.org_id = m.org_id
    c.token_sealed = await container.sealer.seal(token, token_context(c))
    c.token_hint = token[-4:]
    c.created_by = m.user_id
    record(
        session,
        m.actor,
        "github.connected",
        target_type="organization",
        target_id=m.org_id,
        org_id=m.org_id,
        login=login,
    )
    await session.commit()
    await cache_delete(container.kv, f"gh:repos:{m.org_id}", "github")


async def disconnect(container: Container, session: AsyncSession, m: Member) -> None:
    m.require("admin", "Disconnecting GitHub")
    repo = ConnectionRepository(session, m.scope)
    c = await repo.current()
    if c is not None:
        await repo.delete(c)
        record(
            session,
            m.actor,
            "github.disconnected",
            target_type="organization",
            target_id=m.org_id,
            org_id=m.org_id,
        )
        await session.commit()
    await cache_delete(container.kv, f"gh:repos:{m.org_id}", "github")


def _repo_out(r: GitHubRepo) -> GitHubRepoOut:
    return GitHubRepoOut(
        full_name=r.full_name,
        html_url=r.html_url,
        default_branch=r.default_branch,
        private=r.private,
        description=r.description,
        pushed_at=r.pushed_at,
        can_create_webhook=r.can_admin,
    )


async def list_repos(container: Container, session: AsyncSession, m: Member) -> list[GitHubRepoOut]:
    """The repositories the token can see. Cached per organization (GITHUB_CACHE_TTL_S),
    dropped when the connection changes."""
    key = f"gh:repos:{m.org_id}"
    cached = await cache_get(container.kv, key, "github")
    if cached is not None:
        return [GitHubRepoOut.model_validate(r) for r in orjson.loads(cached)]
    if await ConnectionRepository(session, m.scope).current() is None:
        raise AppError("Connect GitHub first (Settings, GitHub)", code="github_not_connected")
    repos = [_repo_out(r) for r in await (await client_for(container, session, m.scope)).repos()]
    await cache_set(
        container.kv,
        key,
        orjson.dumps([r.model_dump() for r in repos]),
        container.settings.github_cache_ttl_s,
        "github",
    )
    return repos


async def branches(
    container: Container, session: AsyncSession, m: Member, full_name: str
) -> list[str]:
    return await (await client_for(container, session, m.scope)).branches(full_name)


async def connect_repository(
    container: Container,
    session: AsyncSession,
    m: Member,
    project_id: uuid.UUID,
    data: RepositoryConnect,
) -> Repository:
    m.require("admin", "Connecting a repository")
    project = await ProjectRepository(session, m.scope).require(project_id)
    repos = RepositoryRepository(session, m.scope)
    if await repos.for_project(project.id):
        raise ConflictError(
            "This project already has a repository. Disconnect it first",
            code="repository_connected",
        )
    client = await client_for(container, session, m.scope)
    gh = await client.repo(data.full_name)
    secret = secrets.token_urlsafe(32)
    r = repos.add(
        Repository(
            id=uuid.uuid4(),
            project_id=project.id,
            full_name=gh.full_name,
            clone_url=gh.clone_url,
            html_url=gh.html_url,
            default_branch=gh.default_branch,
            private=gh.private,
            dockerfile_path=data.dockerfile_path,
            build_context=data.build_context,
            webhook_secret_sealed=b"",
            created_by=m.user_id,
        )
    )
    r.webhook_secret_sealed = await container.sealer.seal(secret, webhook_context(r))
    try:
        r.webhook_id = await client.create_hook(
            gh.full_name, container.settings.webhook_url, secret
        )
    except AppError as exc:
        # The repository still builds and deploys by hand; pushes just do not trigger it.
        r.webhook_error = exc.message
    record(
        session,
        m.actor,
        "repository.connected",
        target_type="project",
        target_id=project.id,
        org_id=m.org_id,
        project_id=project.id,
        repository=gh.full_name,
        webhook=bool(r.webhook_id),
    )
    await session.commit()
    return r


async def disconnect_repository(
    container: Container, session: AsyncSession, m: Member, project_id: uuid.UUID
) -> None:
    m.require("admin", "Disconnecting a repository")
    repos = RepositoryRepository(session, m.scope)
    r = await repos.for_project(project_id)
    if r is None:
        return
    if r.webhook_id:
        # The hook may already be gone on GitHub; its secret dies with the row anyway.
        with contextlib.suppress(AppError):
            await (await client_for(container, session, m.scope)).delete_hook(
                r.full_name, r.webhook_id
            )
    record(
        session,
        m.actor,
        "repository.disconnected",
        target_type="project",
        target_id=project_id,
        org_id=m.org_id,
        project_id=project_id,
        repository=r.full_name,
    )
    await repos.delete(r)
    await session.commit()
