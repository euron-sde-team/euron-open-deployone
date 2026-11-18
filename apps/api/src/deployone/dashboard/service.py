"""The overview: counts and a 14-day deployment series per organization.

Cached in Redis for ``DASHBOARD_CACHE_TTL_S`` (key ``dash:<org>``) and dropped explicitly
whenever a deployment finishes (deployments/release.py calls ``invalidate``), so a release
appears at once while repeated dashboard loads cost one Redis read. The recent deployments
list is never cached (it is one indexed query).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import orjson
from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.confirmations.models import Confirmation
from deployone.core.container import Container
from deployone.core.kv import cache_delete, cache_get, cache_set
from deployone.dashboard.schemas import DayPoint, OverviewCounts, OverviewOut
from deployone.deployments import service as deployments
from deployone.deployments.models import Deployment
from deployone.domains.models import Domain
from deployone.orgs.access import Member
from deployone.projects.models import Environment, Project
from deployone.servers.models import Server


def _key(org_id: uuid.UUID) -> str:
    return f"dash:{org_id}"


async def invalidate(container: Container, org_id: uuid.UUID) -> None:
    await cache_delete(container.kv, _key(org_id), "dashboard")


async def _counts(
    session: AsyncSession, org_id: uuid.UUID
) -> tuple[OverviewCounts, list[DayPoint]]:
    since = datetime.now(UTC) - timedelta(days=7)
    servers = (
        await session.execute(
            select(func.count(), func.count().filter(Server.status == "ready")).where(
                Server.org_id == org_id
            )
        )
    ).one()
    projects = (
        await session.scalar(
            select(func.count()).select_from(Project).where(Project.org_id == org_id)
        )
        or 0
    )
    envs = (
        await session.execute(
            select(func.count(), func.count(Environment.current_deployment_id)).where(
                Environment.org_id == org_id
            )
        )
    ).one()
    week = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Deployment.live_at.is_not(None)),
                func.count().filter(Deployment.status == "failed"),
                func.count().filter(Deployment.kind == "rollback"),
            ).where(Deployment.org_id == org_id, Deployment.created_at >= since)
        )
    ).one()
    durations = await session.scalar(
        select(
            func.percentile_cont(0.5).within_group(
                func.extract("epoch", Deployment.live_at - Deployment.created_at)
            )
        ).where(
            Deployment.org_id == org_id,
            Deployment.live_at.is_not(None),
            Deployment.created_at >= since,
        )
    )
    pending = (
        await session.scalar(
            select(func.count())
            .select_from(Confirmation)
            .where(Confirmation.org_id == org_id, Confirmation.status == "pending")
        )
        or 0
    )
    domains = (
        await session.execute(
            select(func.count(), func.count().filter(Domain.status == "active")).where(
                Domain.org_id == org_id
            )
        )
    ).one()
    start = (datetime.now(UTC) - timedelta(days=13)).date()
    day = cast(Deployment.created_at, Date)
    rows = (
        await session.execute(
            select(
                day,
                func.sum(case((Deployment.live_at.is_not(None), 1), else_=0)),
                func.sum(case((Deployment.status == "failed", 1), else_=0)),
            )
            .where(
                Deployment.org_id == org_id,
                Deployment.created_at >= datetime.combine(start, datetime.min.time(), UTC),
            )
            .group_by(day)
        )
    ).all()
    by_day = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in rows}
    series = [
        DayPoint(
            date=(start + timedelta(days=i)).isoformat(),
            succeeded=by_day.get(start + timedelta(days=i), (0, 0))[0],
            failed=by_day.get(start + timedelta(days=i), (0, 0))[1],
        )
        for i in range(14)
    ]
    total, live, failed, rollbacks = (int(x or 0) for x in week)
    finished = live + failed
    counts = OverviewCounts(
        servers=int(servers[0]),
        servers_ready=int(servers[1]),
        projects=int(projects),
        environments=int(envs[0]),
        live_environments=int(envs[1]),
        deployments_7d=total,
        succeeded_7d=live,
        failed_7d=failed,
        rollbacks_7d=rollbacks,
        success_rate_7d=round(100 * live / finished, 1) if finished else None,
        median_release_s=round(float(durations), 1) if durations is not None else None,
        pending_confirmations=int(pending),
        domains=int(domains[0]),
        domains_active=int(domains[1]),
    )
    return counts, series


async def overview(container: Container, session: AsyncSession, m: Member) -> OverviewOut:
    cached = await cache_get(container.kv, _key(m.org_id), "dashboard")
    if cached is not None:
        data = orjson.loads(cached)
        counts, series = (
            OverviewCounts.model_validate(data["counts"]),
            [DayPoint.model_validate(p) for p in data["series"]],
        )
    else:
        counts, series = await _counts(session, m.org_id)
        await cache_set(
            container.kv,
            _key(m.org_id),
            orjson.dumps(
                {"counts": counts.model_dump(), "series": [p.model_dump() for p in series]}
            ),
            container.settings.dashboard_cache_ttl_s,
            "dashboard",
        )
    recent, _ = await deployments.list_page(
        session, m, project_id=None, environment_id=None, status=None, cursor=None, limit=8
    )
    return OverviewOut(counts=counts, series=series, recent=recent)
