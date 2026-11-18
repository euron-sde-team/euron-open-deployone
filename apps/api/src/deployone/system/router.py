"""Health, readiness, metrics, version and instance state."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select, text

from deployone import __version__
from deployone.auth.dependencies import InstanceAdmin
from deployone.builds import builder
from deployone.core.deps import ContainerDep, SessionDep
from deployone.core.schemas import ApiModel
from deployone.system.models import WorkerHeartbeat

health_router = APIRouter(tags=["system"])
router = APIRouter(tags=["system"])


@health_router.get("/healthz", summary="Liveness")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


async def _probe(name: str, coro: Awaitable[Any]) -> tuple[str, dict[str, Any]]:
    t0 = time.perf_counter()
    try:
        await asyncio.wait_for(coro, timeout=2)
        return name, {"ok": True, "ms": round((time.perf_counter() - t0) * 1000, 1)}
    except Exception as exc:
        return name, {"ok": False, "error": type(exc).__name__}


@health_router.get("/readyz", summary="Readiness: Postgres and Redis reachable")
async def readyz(container: ContainerDep, response: Response) -> dict[str, Any]:
    async def pg() -> None:
        async with container.db.engine.connect() as conn:
            await conn.execute(text("select 1"))

    checks = dict(
        await asyncio.gather(_probe("postgres", pg()), _probe("redis", container.redis.ping()))
    )
    ok = all(c["ok"] for c in checks.values())
    response.status_code = 200 if ok else 503
    return {"status": "ready" if ok else "unavailable", "checks": checks}


@health_router.get("/metrics", summary="Prometheus metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class MetaOut(ApiModel):
    name: str
    version: str
    github_api_url: str
    acme_directory_url: str
    registry_host: str
    confirmation_ttl_s: int


@router.get("/api/v1/meta", response_model=MetaOut, summary="Version and public configuration")
async def meta(container: ContainerDep) -> MetaOut:
    s = container.settings
    return MetaOut(
        name="Euron Open DeployOne",
        version=__version__,
        github_api_url=s.github_api_url,
        acme_directory_url=s.acme_directory_url,
        registry_host=s.registry_host,
        confirmation_ttl_s=s.confirmation_ttl_s,
    )


class WorkerOut(ApiModel):
    name: str
    started_at: datetime
    last_seen_at: datetime
    alive: bool
    version: str
    stats: dict[str, Any]


class SystemOut(ApiModel):
    version: str
    environment: str
    storage: str
    key_mode: str
    builder_reachable: bool
    workers: list[WorkerOut]
    counts: dict[str, int]


@router.get(
    "/api/v1/system",
    response_model=SystemOut,
    summary="Instance state and worker heartbeats (instance administrators)",
)
async def system(_: InstanceAdmin, session: SessionDep, container: ContainerDep) -> SystemOut:
    from deployone.builds.models import Build
    from deployone.deployments.models import Deployment
    from deployone.orgs.models import Organization, User
    from deployone.servers.models import Server

    s = container.settings
    alive_after = datetime.now(UTC) - timedelta(seconds=max(s.worker_poll_interval_s * 5, 30))
    beats = (
        await session.scalars(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(50)
        )
    ).all()
    counts = {}
    for label, model in (
        ("organizations", Organization),
        ("users", User),
        ("servers", Server),
        ("builds", Build),
        ("deployments", Deployment),
    ):
        counts[label] = int(await session.scalar(select(func.count()).select_from(model)) or 0)
    return SystemOut(
        version=__version__,
        environment=s.environment,
        storage=s.storage,
        key_mode=s.key_mode,
        builder_reachable=await builder.ping(s),
        workers=[
            WorkerOut(
                name=b.name,
                started_at=b.started_at,
                last_seen_at=b.last_seen_at,
                alive=b.last_seen_at >= alive_after,
                version=b.version,
                stats=b.stats or {},
            )
            for b in beats
        ],
        counts=counts,
    )
