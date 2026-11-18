"""Projects and environments. Admins create and change them; everyone in the organization
sees them. Listing is a fixed number of queries whatever the number of projects."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import record
from deployone.builds.models import Build
from deployone.core.errors import ConflictError, UnprocessableError
from deployone.core.scope import OrgScope, ScopedRepository
from deployone.core.text import slugify
from deployone.deployments.models import Deployment
from deployone.domains.models import Domain
from deployone.github.models import Repository
from deployone.orgs.access import Member
from deployone.projects.models import Environment, Project
from deployone.projects.schemas import (
    EnvironmentCreate,
    EnvironmentOut,
    EnvironmentUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    ReleaseSummary,
    RepositoryOut,
    ServerRef,
)
from deployone.servers.models import Server
from deployone.servers.repository import ServerRepository
from deployone.variables.models import EnvironmentVariable


class ProjectRepository(ScopedRepository[Project]):
    model = Project
    noun = "Project"


class EnvironmentRepository(ScopedRepository[Environment]):
    model = Environment
    noun = "Environment"


def default_hostname(env_name: str, project_slug: str, base_domain: str | None) -> str | None:
    if not base_domain:
        return None
    label = f"{env_name}-{project_slug}"[:63].strip("-")
    return f"{label}.{base_domain}"


async def _counts(
    session: AsyncSession, scope: OrgScope, column: object, ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    model = column.class_  # type: ignore[attr-defined]
    rows = await session.execute(
        select(column, func.count())  # type: ignore[call-overload]
        .where(model.org_id == scope.org_id, column.in_(ids))  # type: ignore[attr-defined]
        .group_by(column)
    )
    return {k: int(v) for k, v in rows.all()}


async def build_out(
    session: AsyncSession, scope: OrgScope, projects: list[Project]
) -> list[ProjectOut]:
    ids = [p.id for p in projects]
    if not ids:
        return []
    envs = await EnvironmentRepository(session, scope).all(
        Environment.project_id.in_(ids), order_by=[Environment.position, Environment.name]
    )
    env_ids = [e.id for e in envs]
    repos = {
        r.project_id: r
        for r in (
            await session.scalars(
                select(Repository).where(
                    Repository.org_id == scope.org_id, Repository.project_id.in_(ids)
                )
            )
        ).all()
    }
    servers = (
        {
            s.id: s
            for s in await ServerRepository(session, scope).all(
                Server.id.in_({e.server_id for e in envs})
            )
        }
        if envs
        else {}
    )
    current_ids = [e.current_deployment_id for e in envs if e.current_deployment_id]
    current: dict[uuid.UUID, tuple[Deployment, Build]] = {}
    if current_ids:
        rows = await session.execute(
            select(Deployment, Build)
            .join(Build, Build.id == Deployment.build_id)
            .where(Deployment.org_id == scope.org_id, Deployment.id.in_(current_ids))
        )
        current = {d.id: (d, b) for d, b in rows.all()}
    last_status: dict[uuid.UUID, str] = {}
    if env_ids:
        latest = (
            select(Deployment.environment_id, func.max(Deployment.created_at).label("at"))
            .where(Deployment.org_id == scope.org_id, Deployment.environment_id.in_(env_ids))
            .group_by(Deployment.environment_id)
            .subquery()
        )
        rows2 = await session.execute(
            select(Deployment.environment_id, Deployment.status).join(
                latest,
                (latest.c.environment_id == Deployment.environment_id)
                & (latest.c.at == Deployment.created_at),
            )
        )
        last_status = {k: str(v) for k, v in rows2.all()}
    domain_counts = await _counts(session, scope, Domain.environment_id, env_ids)
    var_counts = await _counts(session, scope, EnvironmentVariable.environment_id, env_ids)
    domain_hosts: dict[uuid.UUID, list[str]] = {}
    if env_ids:
        for d in (
            await session.scalars(
                select(Domain)
                .where(Domain.org_id == scope.org_id, Domain.environment_id.in_(env_ids))
                .order_by(Domain.hostname)
            )
        ).all():
            domain_hosts.setdefault(d.environment_id, []).append(d.hostname)

    def env_out(e: Environment) -> EnvironmentOut:
        s = servers.get(e.server_id)
        summary = None
        if e.current_deployment_id and e.current_deployment_id in current:
            d, b = current[e.current_deployment_id]
            summary = ReleaseSummary(
                deployment_id=d.id,
                number=d.number,
                status=d.status,
                build_number=b.number,
                commit_sha=b.commit_sha,
                commit_message=b.commit_message,
                image_digest=b.image_digest,
                live_at=d.live_at,
            )
        hosts = ([e.hostname] if e.hostname else []) + domain_hosts.get(e.id, [])
        return EnvironmentOut(
            id=e.id,
            project_id=e.project_id,
            name=e.name,
            kind=e.kind,
            branch=e.branch,
            server=ServerRef(
                id=e.server_id, name=s.name if s else "?", status=s.status if s else "failed"
            ),
            container_port=e.container_port,
            health_path=e.health_path,
            auto_deploy=e.auto_deploy,
            hostname=e.hostname,
            urls=[f"https://{h}" for h in hosts],
            current=summary,
            last_deployment_status=last_status.get(e.id),
            domains=domain_counts.get(e.id, 0),
            variables=var_counts.get(e.id, 0),
            requires_confirmation=e.kind == "production",
        )

    out = []
    for p in projects:
        r = repos.get(p.id)
        out.append(
            ProjectOut(
                id=p.id,
                org_id=p.org_id,
                name=p.name,
                slug=p.slug,
                description=p.description,
                repository=RepositoryOut(
                    full_name=r.full_name,
                    html_url=r.html_url,
                    default_branch=r.default_branch,
                    private=r.private,
                    dockerfile_path=r.dockerfile_path,
                    build_context=r.build_context,
                    webhook_active=bool(r.webhook_id),
                    webhook_error=r.webhook_error,
                )
                if r
                else None,
                environments=[env_out(e) for e in envs if e.project_id == p.id],
                created_at=p.created_at,
            )
        )
    return out


async def list_out(session: AsyncSession, m: Member) -> list[ProjectOut]:
    projects = await ProjectRepository(session, m.scope).all(order_by=[Project.name])
    return await build_out(session, m.scope, projects)


async def get_out(session: AsyncSession, scope: OrgScope, project_id: uuid.UUID) -> ProjectOut:
    p = await ProjectRepository(session, scope).require(project_id)
    return (await build_out(session, scope, [p]))[0]


async def create(session: AsyncSession, m: Member, data: ProjectCreate) -> Project:
    m.require("admin", "Creating a project")
    repo = ProjectRepository(session, m.scope)
    base = slugify(data.name, "project")[:40]
    slug, n = base, 2
    while await session.scalar(repo.select(Project.slug == slug)):
        slug = f"{base[:36]}-{n}"
        n += 1
    p = repo.add(
        Project(
            id=uuid.uuid4(),
            name=data.name.strip(),
            slug=slug,
            description=data.description,
            created_by=m.user_id,
        )
    )
    record(
        session,
        m.actor,
        "project.created",
        target_type="project",
        target_id=p.id,
        org_id=m.org_id,
        project_id=p.id,
        name=p.name,
    )
    await session.commit()
    return p


async def update(
    session: AsyncSession, m: Member, project_id: uuid.UUID, data: ProjectUpdate
) -> None:
    m.require("admin", "Changing a project")
    p = await ProjectRepository(session, m.scope).require(project_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("name"):
        p.name = changes["name"].strip()
    if changes.get("description") is not None:
        p.description = changes["description"]
    record(
        session,
        m.actor,
        "project.updated",
        target_type="project",
        target_id=p.id,
        org_id=m.org_id,
        project_id=p.id,
        fields=sorted(changes),
    )
    await session.commit()


async def delete(
    session: AsyncSession, m: Member, project_id: uuid.UUID
) -> list[tuple[uuid.UUID, str]]:
    """Delete the project and everything under it. Returns (server, route) pairs whose proxy
    routes the caller should remove from the servers."""
    m.require("admin", "Deleting a project")
    repo = ProjectRepository(session, m.scope)
    p = await repo.require(project_id)
    envs = await EnvironmentRepository(session, m.scope).all(Environment.project_id == p.id)
    routes = [(e.server_id, route_id(e.id)) for e in envs]
    record(
        session,
        m.actor,
        "project.deleted",
        target_type="project",
        target_id=p.id,
        org_id=m.org_id,
        project_id=p.id,
        name=p.name,
    )
    await repo.delete(p)
    await session.commit()
    return routes


def route_id(environment_id: uuid.UUID) -> str:
    return f"env-{environment_id.hex[:20]}"


async def create_environment(
    session: AsyncSession, m: Member, project_id: uuid.UUID, data: EnvironmentCreate
) -> Environment:
    m.require("admin", "Creating an environment")
    if data.kind == "production" and data.auto_deploy:
        raise UnprocessableError(
            "Production environments never deploy on a push: every release is confirmed by a "
            "person",
            code="production_auto_deploy_refused",
        )
    p = await ProjectRepository(session, m.scope).require(project_id)
    server = await ServerRepository(session, m.scope).require(data.server_id)
    repo = EnvironmentRepository(session, m.scope)
    if await session.scalar(
        repo.select(Environment.project_id == p.id, Environment.name == data.name)
    ):
        raise ConflictError(
            "This project already has an environment with this name", code="environment_name_taken"
        )
    position = await repo.count(Environment.project_id == p.id)
    e = repo.add(
        Environment(
            id=uuid.uuid4(),
            project_id=p.id,
            name=data.name,
            kind=data.kind,
            branch=data.branch,
            server_id=server.id,
            container_port=data.container_port,
            health_path=data.health_path,
            auto_deploy=data.auto_deploy,
            hostname=default_hostname(data.name, p.slug, server.base_domain),
            position=position,
        )
    )
    record(
        session,
        m.actor,
        "environment.created",
        target_type="environment",
        target_id=e.id,
        org_id=m.org_id,
        project_id=p.id,
        name=e.name,
        kind=e.kind,
        server=server.name,
    )
    await session.commit()
    return e


async def update_environment(
    session: AsyncSession, m: Member, env: Environment, data: EnvironmentUpdate
) -> None:
    m.require("admin", "Changing an environment")
    changes = data.model_dump(exclude_unset=True)
    if env.kind == "production" and changes.get("auto_deploy"):
        raise UnprocessableError(
            "Production environments never deploy on a push: every release is confirmed by a "
            "person",
            code="production_auto_deploy_refused",
        )
    if changes.get("server_id") and changes["server_id"] != env.server_id:
        if env.current_deployment_id:
            raise ConflictError(
                "This environment has a live release. Moving it to another server is not supported "
                "in 0.1.0",
                code="environment_has_release",
            )
        server = await ServerRepository(session, m.scope).require(changes["server_id"])
        p = await ProjectRepository(session, m.scope).require(env.project_id)
        env.server_id = server.id
        env.hostname = default_hostname(env.name, p.slug, server.base_domain)
    for field in ("branch", "container_port", "health_path", "auto_deploy"):
        if changes.get(field) is not None:
            setattr(env, field, changes[field])
    record(
        session,
        m.actor,
        "environment.updated",
        target_type="environment",
        target_id=env.id,
        org_id=m.org_id,
        project_id=env.project_id,
        fields=sorted(changes),
    )
    await session.commit()


async def delete_environment(
    session: AsyncSession, m: Member, env: Environment
) -> tuple[uuid.UUID, str]:
    m.require("admin", "Deleting an environment")
    record(
        session,
        m.actor,
        "environment.deleted",
        target_type="environment",
        target_id=env.id,
        org_id=m.org_id,
        project_id=env.project_id,
        name=env.name,
    )
    result = (env.server_id, route_id(env.id))
    await EnvironmentRepository(session, m.scope).delete(env)
    await session.commit()
    return result
