"""The build and release worker: ``deployone worker``.

One loop. Each pass, while there is capacity (``BUILD_CONCURRENCY`` releases and builds,
two server setups):

1. claim queued deployments (deployments/release.py; at most one active per
   environment, enforced by a unique index) and run them, building first when needed;
2. claim standalone queued builds (``POST /api/v1/builds``);
3. claim servers waiting for their SSH setup (servers/setup.py);
4. move domains along (route, then certificate checks) (domains/service.py);
5. every 30 seconds, housekeeping: expire unconfirmed confirmations and undelivered agent
   operations, fail setups and releases whose worker died, mark silent servers offline.

Between passes it blocks on the Redis wake-up list (core/queue.py), so new work starts at
once, and polls Postgres every ``WORKER_POLL_INTERVAL_S`` regardless. Stateless and safe
to run as several replicas. SIGTERM stops claiming and lets running work finish.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
import uuid
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

from prometheus_client import start_http_server
from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert

from deployone import __version__
from deployone.agents import service as agents
from deployone.builds import service as builds
from deployone.builds.models import Build
from deployone.confirmations.service import expire_stale
from deployone.core import metrics, queue
from deployone.core.config import Settings, get_settings
from deployone.core.container import Container
from deployone.core.db import import_all_models
from deployone.core.logs import configure_logging
from deployone.deployments import release
from deployone.deployments.models import Deployment
from deployone.domains import service as domains
from deployone.servers import repository as servers
from deployone.servers.setup import run_setup
from deployone.system.models import WorkerHeartbeat

log = logging.getLogger("deployone.worker")
SHUTDOWN_GRACE_S = 120.0
HOUSEKEEPING_S = 30.0
SETUP_SLOTS = 2


def worker_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


class Worker:
    def __init__(self, container: Container, settings: Settings, name: str | None = None) -> None:
        self.c = container
        self.settings = settings
        self.name = name or worker_name()
        self.started_at = datetime.now(UTC)
        self.stats: dict[str, Any] = {
            "loops": 0,
            "releases": 0,
            "builds": 0,
            "setups": 0,
            "errors": 0,
        }
        self.work: set[asyncio.Task[Any]] = set()
        self.setups: set[asyncio.Task[Any]] = set()
        self._last_housekeeping = 0.0

    def _spawn(
        self, pool: set[asyncio.Task[Any]], coro: Coroutine[Any, Any, Any], label: str
    ) -> None:
        task = asyncio.create_task(coro, name=label)
        pool.add(task)

        def done(t: asyncio.Task[Any]) -> None:
            pool.discard(t)
            if not t.cancelled() and t.exception() is not None:
                self.stats["errors"] += 1
                log.error("work item failed", exc_info=t.exception(), extra={"item": label})

        task.add_done_callback(done)

    async def heartbeat(self) -> None:
        async with self.c.db.sessionmaker() as session:
            stmt = insert(WorkerHeartbeat).values(
                name=self.name,
                started_at=self.started_at,
                last_seen_at=datetime.now(UTC),
                version=__version__,
                stats=self.stats,
            )
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.name],
                    set_={"last_seen_at": stmt.excluded.last_seen_at, "stats": stmt.excluded.stats},
                )
            )
            await session.commit()

    async def _release(self, deployment_id: uuid.UUID) -> None:
        outcome = await release.process(self.c, deployment_id, self.name)
        self.stats["releases"] += 1
        log.info(
            "release finished", extra={"deployment_id": str(deployment_id), "outcome": outcome}
        )

    async def _build(self, build_id: uuid.UUID) -> None:
        b = await builds.run(self.c, build_id, self.name)
        self.stats["builds"] += 1
        log.info("build finished", extra={"build_id": str(build_id), "status": b.status})

    async def _setup(self, server_id: uuid.UUID) -> None:
        status = await run_setup(self.c, server_id)
        self.stats["setups"] += 1
        log.info("server setup finished", extra={"server_id": str(server_id), "status": status})

    async def claim_build(self) -> uuid.UUID | None:
        """A queued build no queued or running deployment is waiting on (those build as
        part of their release)."""
        cutoff = datetime.now(UTC) - timedelta(seconds=2)
        async with self.c.db.sessionmaker() as session:
            build_id = await session.scalar(
                select(Build.id)
                .where(
                    Build.status == "queued",
                    Build.created_at < cutoff,
                    ~exists().where(
                        Deployment.build_id == Build.id,
                        Deployment.status.in_(("queued", "building", "releasing")),
                    ),
                )
                .order_by(Build.created_at)
                .limit(1)
            )
        return uuid.UUID(str(build_id)) if build_id else None

    async def claim(self) -> int:
        claimed = 0
        while len(self.work) < self.settings.build_concurrency:
            async with self.c.db.sessionmaker() as session:
                deployment_id = await release.claim_next(session, self.name)
            if deployment_id is None:
                break
            self._spawn(self.work, self._release(deployment_id), f"release:{deployment_id}")
            claimed += 1
        if len(self.work) < self.settings.build_concurrency:
            build_id = await self.claim_build()
            if build_id is not None:
                self._spawn(self.work, self._build(build_id), f"build:{build_id}")
                claimed += 1
        while len(self.setups) < SETUP_SLOTS:
            async with self.c.db.sessionmaker() as session:
                server_id = await servers.claim_setup(session, self.name)
            if server_id is None:
                break
            self._spawn(self.setups, self._setup(server_id), f"setup:{server_id}")
            claimed += 1
        return claimed

    async def housekeeping(self) -> None:
        if time.monotonic() - self._last_housekeeping < HOUSEKEEPING_S:
            return
        self._last_housekeeping = time.monotonic()
        stale_after = timedelta(
            seconds=self.settings.build_timeout_s + self.settings.release_health_timeout_s + 900
        )
        async with self.c.db.sessionmaker() as session:
            expired = await expire_stale(session)
            jobs = await agents.expire_stale(session)
            setups = await servers.fail_stale_setups(
                session, timedelta(seconds=self.settings.ssh_command_timeout_s * 3)
            )
            offline = await servers.mark_offline(
                session, timedelta(seconds=self.settings.agent_offline_after_s)
            )
            cutoff = datetime.now(UTC) - stale_after
            stuck = await session.execute(
                update(Deployment)
                .where(
                    Deployment.status.in_(("building", "releasing")), Deployment.started_at < cutoff
                )
                .values(
                    status="failed",
                    failure_stage="internal",
                    error="The worker running this release stopped",
                    finished_at=datetime.now(UTC),
                )
            )
            await session.execute(
                update(Build)
                .where(
                    Build.status.in_(("cloning", "building", "pushing")), Build.started_at < cutoff
                )
                .values(
                    status="failed",
                    error="The worker running this build stopped",
                    finished_at=datetime.now(UTC),
                )
            )
            await session.commit()
        if expired or jobs or setups or offline or stuck.rowcount:  # type: ignore[attr-defined]
            log.info(
                "housekeeping",
                extra={
                    "expired_confirmations": expired,
                    "expired_jobs": jobs,
                    "failed_setups": setups,
                    "offline_servers": offline,
                },
            )

    async def tick(self) -> int:
        self.stats["loops"] += 1
        try:
            await self.heartbeat()
            claimed = await self.claim()
            claimed += await domains.sweep(self.c)
            await self.housekeeping()
        except Exception:
            self.stats["errors"] += 1
            metrics.WORKER_TICKS.labels("error").inc()
            log.exception("worker loop failed")
            return 0
        metrics.WORKER_TICKS.labels("ok").inc()
        return claimed

    async def serve(self, stop: asyncio.Event) -> None:
        log.info("worker started", extra={"worker": self.name})
        while not stop.is_set():
            claimed = await self.tick()
            if claimed:
                continue
            waiter = asyncio.create_task(
                queue.wait(self.c.redis, queue.WORKER, self.settings.worker_poll_interval_s)
            )
            stopper = asyncio.create_task(stop.wait())
            await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
            for t in (waiter, stopper):
                t.cancel()
        running = self.work | self.setups
        if running:
            log.info("waiting for running work", extra={"items": len(running)})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    asyncio.gather(*running, return_exceptions=True), timeout=SHUTDOWN_GRACE_S
                )
        log.info("worker stopped", extra={"worker": self.name})


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    import_all_models()
    if settings.worker_metrics_port:
        start_http_server(settings.worker_metrics_port)
    container = Container.build(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    worker = Worker(container, settings)
    try:
        await worker.serve(stop)
    finally:
        await container.close()
