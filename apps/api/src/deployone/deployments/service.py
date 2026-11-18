"""Requesting deployments and rollbacks, and reading deployment history.

A production environment is refused here, on every path (deploy, rollback, webhook): the
only way to create a production deployment is ``confirmations.begin`` (A3). The worker
checks again before it releases anything (deployments/release.py).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.agents.service import recent_for_deployment
from deployone.audit.service import Actor, record
from deployone.builds import service as builds
from deployone.builds.models import Build
from deployone.core import queue
from deployone.core.container import Container
from deployone.core.errors import AppError, ConflictError, UnprocessableError
from deployone.core.schemas import decode_cursor, encode_cursor
from deployone.core.scope import OrgScope, ScopedRepository
from deployone.deployments.models import Deployment
from deployone.deployments.schemas import BuildOut, DeploymentDetail, DeploymentOut, StepOut
from deployone.domains.models import Domain
from deployone.orgs.access import Member
from deployone.projects.models import Environment, Project
from deployone.projects.service import EnvironmentRepository, ProjectRepository
from deployone.servers.models import Server


class DeploymentRepository(ScopedRepository[Deployment]):
    model = Deployment
    noun = "Deployment"


class ConfirmationRequiredError(AppError):
    status_code = 409
    code = "confirmation_required"


def refuse_production(env: Environment, what: str) -> None:
    if env.kind == "production":
        raise ConfirmationRequiredError(
            f"{what} to {env.name} is a production release: prepare it with POST "
            "/api/v1/confirmations, then confirm it with the token and digest it returns. "
            "There is no other way",
            details={"environment_id": str(env.id)},
        )


async def new_deployment(
    session: AsyncSession,
    scope: OrgScope,
    env: Environment,
    build_id: uuid.UUID,
    *,
    kind: str,
    trigger: str,
    actor: Actor,
    confirmation_id: uuid.UUID | None = None,
    rollback_of_id: uuid.UUID | None = None,
) -> Deployment:
    """A queued deployment (flushed, not committed). The one constructor every path uses."""
    d = DeploymentRepository(session, scope).add(
        Deployment(
            id=uuid.uuid4(),
            project_id=env.project_id,
            environment_id=env.id,
            server_id=env.server_id,
            build_id=build_id,
            number=await builds.next_number(
                session, scope, env.project_id, "next_deployment_number"
            ),
            kind=kind,
            status="queued",
            trigger=trigger,
            confirmation_id=confirmation_id,
            previous_deployment_id=env.current_deployment_id,
            rollback_of_id=rollback_of_id,
            triggered_by=actor.id,
            triggered_by_label=actor.label,
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return d


async def request(
    container: Container,
    session: AsyncSession,
    m: Member,
    environment_id: uuid.UUID,
    *,
    ref: str | None,
    build_id: uuid.UUID | None,
) -> Deployment:
    env = await EnvironmentRepository(session, m.scope).require(environment_id)
    refuse_production(env, "Deploying")
    m.require("deployer", f"Deploying to {env.name}")
    if build_id is not None:
        b = await builds.BuildRepository(session, m.scope).require(build_id)
        if b.project_id != env.project_id or b.status != "succeeded":
            raise UnprocessableError(
                "Only a successful build of this project can be released",
                code="build_not_releasable",
            )
    else:
        sha = ref if ref and len(ref) >= 7 and all(c in "0123456789abcdef" for c in ref) else None
        b = await builds.create(
            session,
            m.scope,
            env.project_id,
            branch=env.branch if (ref is None or sha) else ref,
            commit_sha=sha,
            trigger="manual",
            triggered_by=m.user_id,
            environment_id=env.id,
        )
    d = await new_deployment(
        session, m.scope, env, b.id, kind="deploy", trigger="manual", actor=m.actor
    )
    record(
        session,
        m.actor,
        "deployment.requested",
        target_type="deployment",
        target_id=d.id,
        org_id=m.org_id,
        project_id=env.project_id,
        environment=env.name,
        build=b.number,
        ref=ref,
    )
    await session.commit()
    await queue.wake(container.redis, queue.WORKER)
    return d


async def rollback_target(
    session: AsyncSession, scope: OrgScope, target: Deployment
) -> Environment:
    env = await EnvironmentRepository(session, scope).require(target.environment_id)
    if target.live_at is None or target.status not in ("superseded", "rolled_back"):
        raise UnprocessableError(
            "Only a release that was live before can be restored", code="not_a_previous_release"
        )
    if env.current_deployment_id == target.id:
        raise ConflictError("This release is already live", code="already_live")
    return env


async def rollback(
    container: Container, session: AsyncSession, m: Member, deployment_id: uuid.UUID
) -> Deployment:
    """Restore an earlier release of the same environment (acceptance criterion A7)."""
    target = await DeploymentRepository(session, m.scope).require(deployment_id)
    env = await rollback_target(session, m.scope, target)
    refuse_production(env, "Rolling back")
    m.require("deployer", f"Rolling back {env.name}")
    d = await new_deployment(
        session,
        m.scope,
        env,
        target.build_id,
        kind="rollback",
        trigger="manual",
        actor=m.actor,
        rollback_of_id=target.id,
    )
    record(
        session,
        m.actor,
        "deployment.rollback_requested",
        target_type="deployment",
        target_id=d.id,
        org_id=m.org_id,
        project_id=env.project_id,
        environment=env.name,
        restores=target.number,
    )
    await session.commit()
    await queue.wake(container.redis, queue.WORKER)
    return d


def build_out(b: Build, project: Project | None) -> BuildOut:
    duration = (
        (b.finished_at - b.started_at).total_seconds() if b.finished_at and b.started_at else None
    )
    return BuildOut(
        id=b.id,
        project_id=b.project_id,
        project_name=project.name if project else "",
        number=b.number,
        branch=b.branch,
        commit_sha=b.commit_sha,
        commit_message=b.commit_message,
        commit_author=b.commit_author,
        status=b.status,
        image_ref=b.image_ref,
        image_digest=b.image_digest,
        error=b.error,
        log_lines=b.log_lines,
        trigger=b.trigger,
        created_at=b.created_at,
        started_at=b.started_at,
        finished_at=b.finished_at,
        duration_s=round(duration, 1) if duration is not None else None,
    )


async def outs(
    session: AsyncSession, scope: OrgScope, rows: list[Deployment]
) -> list[DeploymentOut]:
    if not rows:
        return []
    build_ids = {d.build_id for d in rows}
    env_ids = {d.environment_id for d in rows}
    bs = {
        b.id: b for b in await builds.BuildRepository(session, scope).all(Build.id.in_(build_ids))
    }
    envs = {
        e.id: e
        for e in await EnvironmentRepository(session, scope).all(Environment.id.in_(env_ids))
    }
    projects = {
        p.id: p
        for p in await ProjectRepository(session, scope).all(
            Project.id.in_({d.project_id for d in rows})
        )
    }
    servers = {
        s.id: s
        for s in (
            await session.scalars(
                select(Server).where(
                    Server.org_id == scope.org_id, Server.id.in_({d.server_id for d in rows})
                )
            )
        ).all()
    }
    out = []
    for d in rows:
        e = envs.get(d.environment_id)
        duration = (d.finished_at - d.created_at).total_seconds() if d.finished_at else None
        out.append(
            DeploymentOut(
                id=d.id,
                org_id=d.org_id,
                project_id=d.project_id,
                project_name=projects[d.project_id].name if d.project_id in projects else "",
                environment_id=d.environment_id,
                environment_name=e.name if e else "",
                environment_kind=e.kind if e else "",
                server_id=d.server_id,
                server_name=servers[d.server_id].name if d.server_id in servers else "",
                number=d.number,
                kind=d.kind,
                status=d.status,
                trigger=d.trigger,
                build=build_out(bs[d.build_id], projects.get(d.project_id)),
                confirmation_id=d.confirmation_id,
                previous_deployment_id=d.previous_deployment_id,
                rollback_of_id=d.rollback_of_id,
                container_name=d.container_name,
                failure_stage=d.failure_stage,
                error=d.error,
                triggered_by_label=d.triggered_by_label,
                is_current=bool(e and e.current_deployment_id == d.id),
                can_rollback_to=bool(
                    e
                    and d.live_at
                    and d.status in ("superseded", "rolled_back")
                    and e.current_deployment_id != d.id
                ),
                created_at=d.created_at,
                started_at=d.started_at,
                live_at=d.live_at,
                finished_at=d.finished_at,
                duration_s=round(duration, 1) if duration is not None else None,
            )
        )
    return out


async def list_page(
    session: AsyncSession,
    m: Member,
    *,
    project_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[DeploymentOut], str | None]:
    repo = DeploymentRepository(session, m.scope)
    stmt = repo.select()
    if project_id:
        stmt = stmt.where(Deployment.project_id == project_id)
    if environment_id:
        stmt = stmt.where(Deployment.environment_id == environment_id)
    if status:
        stmt = stmt.where(Deployment.status == status)
    after = decode_cursor(cursor)
    if after:
        at, _, last = after.partition("|")
        try:
            at_dt, last_id = datetime.fromisoformat(at), uuid.UUID(last)
            stmt = stmt.where(
                (Deployment.created_at < at_dt)
                | ((Deployment.created_at == at_dt) & (Deployment.id < last_id))
            )
        except ValueError:
            pass
    rows = list(
        (
            await session.scalars(
                stmt.order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(limit + 1)
            )
        ).all()
    )
    nxt = None
    if len(rows) > limit:
        last_row = rows[limit - 1]
        nxt = encode_cursor(f"{last_row.created_at.isoformat()}|{last_row.id}")
    return await outs(session, m.scope, rows[:limit]), nxt


async def detail(
    session: AsyncSession, scope: OrgScope, deployment_id: uuid.UUID
) -> DeploymentDetail:
    d = await DeploymentRepository(session, scope).require(deployment_id)
    base = (await outs(session, scope, [d]))[0]
    jobs = await recent_for_deployment(session, scope, d.id)
    env = await EnvironmentRepository(session, scope).get(d.environment_id)
    hosts = [env.hostname] if env and env.hostname else []
    hosts += list(
        (
            await session.scalars(
                select(Domain.hostname).where(
                    Domain.org_id == scope.org_id, Domain.environment_id == d.environment_id
                )
            )
        ).all()
    )
    return DeploymentDetail(
        **base.model_dump(),
        steps=[
            StepOut(
                op=j.op,
                status=j.status,
                error=j.error,
                created_at=j.created_at,
                finished_at=j.finished_at,
            )
            for j in jobs
        ],
        urls=[f"https://{h}" for h in hosts],
    )


async def builds_page(
    session: AsyncSession, m: Member, project_id: uuid.UUID | None, limit: int
) -> list[BuildOut]:
    repo = builds.BuildRepository(session, m.scope)
    stmt = repo.select()
    if project_id:
        stmt = stmt.where(Build.project_id == project_id)
    rows = list((await session.scalars(stmt.order_by(Build.created_at.desc()).limit(limit))).all())
    projects = (
        {
            p.id: p
            for p in await ProjectRepository(session, m.scope).all(
                Project.id.in_({b.project_id for b in rows})
            )
        }
        if rows
        else {}
    )
    return [build_out(b, projects.get(b.project_id)) for b in rows]
