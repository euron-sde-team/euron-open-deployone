"""Releasing a deployment on its server (acceptance criteria A2, A3, A6, A7). Worker only.

The order guarantees the live release is never touched until its replacement is proven:

1. Production gate: a production deployment must carry a confirmation that is
   ``executing``, created for exactly this deployment, environment and build. Anything
   else is ``refused`` and nothing runs (defence in depth behind confirmations/service.py).
2. Build the image if it is not built yet (builds/service.py). A failed build fails the
   deployment; the server is never contacted.
3. Pull the image by digest, start a new container next to the live one (its own name,
   its own loopback port), and health-check it. A failed start or health check removes
   the new container; the proxy still points at the live release (A6).
4. Point the proxy at the new container, then probe the public route through the proxy.
   If the probe fails, the route is put back and the new container removed.
5. Only now: the deployment is ``live``, the previous one ``superseded`` (or
   ``rolled_back`` for a rollback), and the previous container is stopped (A7).
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.agents import service as agents
from deployone.agents.proxy import proxy_settings
from deployone.audit.service import Actor, record
from deployone.builds import builder
from deployone.builds import service as builds
from deployone.builds.models import Build
from deployone.confirmations.models import Confirmation
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.locks import advisory_lock, route_lock_name
from deployone.core.scope import OrgScope, locate_org
from deployone.core.text import plural
from deployone.deployments.models import Deployment
from deployone.deployments.service import DeploymentRepository
from deployone.domains.models import Domain
from deployone.logs import streams
from deployone.logs.redaction import Redactor
from deployone.projects.models import Environment, Project
from deployone.projects.service import EnvironmentRepository, route_id
from deployone.servers.models import Server
from deployone.variables.service import resolve

log = logging.getLogger("deployone.release")


class ReleaseFailedError(Exception):
    def __init__(self, message: str, stage: str) -> None:
        super().__init__(message)
        self.message = message
        self.stage = stage


async def claim_next(session: AsyncSession, worker: str) -> uuid.UUID | None:
    """The oldest queued deployment whose environment has nothing building or releasing.
    The partial unique index ``uq_deployments_one_active_per_environment`` makes the claim
    safe across workers: a second claim for the same environment fails and is skipped."""
    candidates = (
        await session.scalars(
            select(Deployment.id)
            .where(Deployment.status == "queued")
            .order_by(Deployment.created_at)
            .limit(20)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for deployment_id in candidates:
        try:
            async with session.begin_nested():
                result = await session.execute(
                    update(Deployment)
                    .where(Deployment.id == deployment_id, Deployment.status == "queued")
                    .values(status="building", claimed_by=worker, started_at=datetime.now(UTC))
                )
        except IntegrityError:
            continue
        if result.rowcount:  # type: ignore[attr-defined]
            await session.commit()
            return uuid.UUID(str(deployment_id))
    await session.rollback()
    return None


def container_name(project_slug: str, env_name: str, number: int) -> str:
    base = re.sub(r"[^a-z0-9-]+", "-", f"{project_slug[:24]}-{env_name[:16]}".lower()).strip("-")
    return f"d1-{base}-{number}"[:63]


class Release:
    def __init__(
        self, container: Container, scope: OrgScope, deployment_id: uuid.UUID, worker: str
    ) -> None:
        self.c = container
        self.scope = scope
        self.id = deployment_id
        self.worker = worker
        self.redactor = Redactor()
        self.actor = Actor(None, f"system:{worker}", "system")

    async def say(self, text: str, stream: str = "system") -> None:
        await streams.append(
            self.c.redis,
            "release",
            self.id,
            [text],
            stream=stream,
            redactor=self.redactor,
            maxlen=self.c.settings.log_stream_max_lines,
            ttl_s=self.c.settings.log_stream_ttl_s,
        )

    async def op(
        self,
        server_id: uuid.UUID,
        op: str,
        params: dict[str, Any],
        *,
        secrets: dict[str, Any] | None = None,
        timeout_s: float = 120,
        stage: str,
    ) -> dict[str, Any]:
        result = await agents.run(
            self.c,
            self.scope,
            server_id,
            op,
            params,
            secrets=secrets,
            deployment_id=self.id,
            timeout_s=timeout_s,
        )
        if not result.ok:
            detail = result.result.get("logs") if isinstance(result.result, dict) else None
            if isinstance(detail, list):
                for row in detail[-30:]:
                    await self.say(f"  | {row}", "stderr")
            raise ReleaseFailedError(result.error or f"{op} failed", stage)
        return result.result

    async def _set(self, **values: object) -> None:
        async with self.c.db.sessionmaker() as session:
            await session.execute(
                update(Deployment)
                .where(Deployment.id == self.id, Deployment.org_id == self.scope.org_id)
                .values(**values)
            )
            await session.commit()

    async def run(self) -> str:
        started = time.perf_counter()
        async with self.c.db.sessionmaker() as session:
            d = await DeploymentRepository(session, self.scope).require(self.id)
            env = await EnvironmentRepository(session, self.scope).require(d.environment_id)
            project = await session.get(Project, d.project_id)
            assert project is not None
            refusal = await self._production_gate(session, d, env)
            if refusal:
                d.status, d.error, d.finished_at = "refused", refusal, datetime.now(UTC)
                record(
                    session,
                    self.actor,
                    "deployment.refused",
                    target_type="deployment",
                    target_id=d.id,
                    org_id=self.scope.org_id,
                    project_id=d.project_id,
                    environment=env.name,
                    reason=refusal,
                )
                await session.commit()
                await self.say(f"Refused: {refusal}", "stderr")
                await streams.mark_done(self.c.redis, "release", self.id)
                metrics.RELEASES.labels(env.kind, d.kind, "refused").inc()
                return "refused"
            build_id, kind, number = d.build_id, d.kind, d.number
            env_id, env_name, env_kind = env.id, env.name, env.kind
            server_id, health_path, port = env.server_id, env.health_path, env.container_port
            hostname, project_slug, project_name = env.hostname, project.slug, project.name
            previous_id = env.current_deployment_id
            d.previous_deployment_id = previous_id
            confirmation_id = d.confirmation_id
            config = await resolve(self.c, session, self.scope, env.id)
            hosts = ([hostname] if hostname else []) + list(
                (
                    await session.scalars(
                        select(Domain.hostname)
                        .where(Domain.org_id == self.scope.org_id, Domain.environment_id == env.id)
                        .order_by(Domain.hostname)
                    )
                ).all()
            )
            previous = await session.get(Deployment, previous_id) if previous_id else None
            prev_name, prev_port = (
                (previous.container_name, previous.host_port) if previous else (None, None)
            )
            await session.commit()
        self.redactor = Redactor(config.secrets)
        outcome, error, stage = "failed", None, None
        name = container_name(project_slug, env_name, number)
        # Held from the moment this release touches the proxy until it is recorded live
        # (or failed), so a domain change cannot write the route from a stale release.
        route_guard = contextlib.AsyncExitStack()
        try:
            b = await self._ensure_build(build_id)
            await self._set(status="releasing")
            await self.say(
                f"==> Releasing build #{b.number} ({(b.commit_sha or '')[:12]}) of {project_name} "
                f"to {env_name}"
            )
            async with self.c.db.sessionmaker() as session:
                server = await session.get(Server, server_id)
            if server is None or server.status != "ready":
                raise ReleaseFailedError(
                    f"The server {server.name if server else ''} is "
                    f"{server.status if server else 'gone'}; it must be ready",
                    "server",
                )
            image = builds.pull_ref(b)
            creds = builder.registry_credentials(self.c.settings)
            await self.say(f"Pulling {image}")
            await self.op(
                server_id,
                "image.pull",
                {"image": image},
                secrets={
                    "auth": {
                        "server": creds.server,
                        "username": creds.username,
                        "password": creds.password,
                    }
                }
                if creds
                else None,
                timeout_s=600,
                stage="pull",
            )
            await self.say(
                f"Starting {name} (port {port}, {plural(len(config.plain), 'variable')}, "
                f"{plural(len(config.secrets), 'secret')})"
            )
            env_plain = {
                **config.plain,
                "DEPLOYONE_ENVIRONMENT": env_name,
                "DEPLOYONE_DEPLOYMENT": str(self.id),
                "DEPLOYONE_COMMIT": b.commit_sha or "",
                "DEPLOYONE_BUILD": str(b.number),
            }
            run = await self.op(
                server_id,
                "container.run",
                {
                    "name": name,
                    "image": image,
                    "deployment_id": str(self.id),
                    "container_port": port,
                    "env": env_plain,
                    "labels": {
                        "one.deployone.environment": str(env_id),
                        "one.deployone.project": project_slug,
                    },
                },
                secrets={"env": config.secrets} if config.secrets else None,
                timeout_s=120,
                stage="start",
            )
            host_port = int(run["host_port"])
            await self._set(
                container_name=name,
                container_id=str(run.get("container_id", ""))[:80],
                host_port=host_port,
            )
            await self.say(
                f"Container {str(run.get('container_id', ''))[:12]} listening on "
                f"127.0.0.1:{host_port}"
            )
            await self.say(
                f"Health check GET {health_path} (up to "
                f"{self.c.settings.release_health_timeout_s}s)"
            )
            try:
                health = await self.op(
                    server_id,
                    "container.health",
                    {
                        "name": name,
                        "host_port": host_port,
                        "path": health_path,
                        "timeout_s": self.c.settings.release_health_timeout_s,
                    },
                    timeout_s=self.c.settings.release_health_timeout_s + 30,
                    stage="health",
                )
            except ReleaseFailedError:
                await self.say(
                    f"Health check failed; removing {name}. The live release keeps serving",
                    "stderr",
                )
                await self._remove(server_id, name)
                raise
            await self.say(
                f"Healthy: HTTP {health.get('status')} after {health.get('attempts', 1)} attempt(s)"
            )
            if hosts:
                await route_guard.enter_async_context(
                    advisory_lock(self.c.db, route_lock_name(env_id))
                )
                async with self.c.db.sessionmaker() as session:
                    hosts = ([hostname] if hostname else []) + list(
                        (
                            await session.scalars(
                                select(Domain.hostname)
                                .where(
                                    Domain.org_id == self.scope.org_id,
                                    Domain.environment_id == env_id,
                                )
                                .order_by(Domain.hostname)
                            )
                        ).all()
                    )
                await self.say(f"Routing {', '.join(hosts)} to {name}")
                await self.op(
                    server_id,
                    "proxy.route",
                    {
                        "route_id": route_id(env_id),
                        "hosts": hosts,
                        "upstream_port": host_port,
                        "tls": True,
                        "proxy": proxy_settings(self.c.settings),
                    },
                    timeout_s=300,
                    stage="route",
                )
                try:
                    probe = await self.op(
                        server_id,
                        "proxy.probe",
                        {"host": hosts[0], "path": health_path, "scheme": "https"},
                        timeout_s=60,
                        stage="route",
                    )
                except ReleaseFailedError:
                    await self.say(
                        "The route did not answer through the proxy; restoring the previous route",
                        "stderr",
                    )
                    await self._restore_route(server_id, env_id, hosts, prev_port)
                    await self._remove(server_id, name)
                    raise
                await self.say(
                    f"Live through the proxy: https://{hosts[0]}{health_path} answered HTTP "
                    f"{probe.get('status')}"
                )
            else:
                await self.say(
                    "No hostname or domain on this environment: attach a domain to reach it from "
                    "outside"
                )
            outcome = "live"
        except ReleaseFailedError as exc:
            error, stage = exc.message, exc.stage
            await self.say(f"Release failed at {exc.stage}: {exc.message}", "stderr")
        except Exception as exc:
            log.exception("release crashed", extra={"deployment_id": str(self.id)})
            error, stage = f"Unexpected error during the release: {type(exc).__name__}", "internal"
            await self.say(error, "stderr")
            await self._remove(server_id, name)
        if outcome == "live" and prev_name and prev_name != name:
            # The new release already answers through the proxy. The one it replaced stops
            # before this one is recorded live, so "live" always means "the only one".
            await self.say(f"Stopping the previous release {prev_name}")
            try:
                await self.op(
                    server_id, "container.stop", {"name": prev_name}, timeout_s=60, stage="cleanup"
                )
            except ReleaseFailedError as exc:
                await self.say(f"Could not stop {prev_name}: {exc.message}", "stderr")
            await self._prune(server_id, env_id)
        try:
            await self._finish(
                outcome, error, stage, env_id, env_kind, kind, previous_id, confirmation_id
            )
        finally:
            await route_guard.aclose()
        await streams.mark_done(self.c.redis, "release", self.id)
        metrics.RELEASES.labels(env_kind, kind, outcome).inc()
        metrics.RELEASE_SECONDS.labels(outcome).observe(time.perf_counter() - started)
        await queue.wake(self.c.redis, queue.WORKER)
        return outcome

    async def _production_gate(
        self, session: AsyncSession, d: Deployment, env: Environment
    ) -> str | None:
        if env.kind != "production":
            return None
        if d.confirmation_id is None:
            return "A production release needs a confirmed confirmation; this one has none"
        c = await session.scalar(
            select(Confirmation).where(
                Confirmation.id == d.confirmation_id, Confirmation.org_id == self.scope.org_id
            )
        )
        if c is None or c.status != "executing":
            return "The confirmation of this production release is not executing"
        if c.deployment_id != d.id or c.environment_id != env.id or c.build_id != d.build_id:
            return "The confirmation was made for a different release"
        return None

    async def _ensure_build(self, build_id: uuid.UUID) -> Build:
        async with self.c.db.sessionmaker() as session:
            b = await builds.BuildRepository(session, self.scope).require(build_id)
        if b.status == "queued":
            await self.say(f"==> Building #{b.number} first (the build log has every line)")
            b = await builds.run(self.c, build_id, self.worker)
        if b.status not in ("succeeded", "failed"):
            b = await builds.wait_finished(
                self.c, self.scope, build_id, self.c.settings.build_timeout_s + 60
            )
        if b.status != "succeeded":
            raise ReleaseFailedError(b.error or "The build failed", "build")
        return b

    async def _remove(self, server_id: uuid.UUID, name: str) -> None:
        try:
            await agents.run(
                self.c,
                self.scope,
                server_id,
                "container.remove",
                {"name": name},
                deployment_id=self.id,
                timeout_s=60,
            )
        except Exception:
            log.warning("could not remove a failed container", extra={"container": name})

    async def _restore_route(
        self, server_id: uuid.UUID, env_id: uuid.UUID, hosts: list[str], prev_port: int | None
    ) -> None:
        try:
            if prev_port:
                await agents.run(
                    self.c,
                    self.scope,
                    server_id,
                    "proxy.route",
                    {
                        "route_id": route_id(env_id),
                        "hosts": hosts,
                        "upstream_port": prev_port,
                        "tls": True,
                        "proxy": proxy_settings(self.c.settings),
                    },
                    deployment_id=self.id,
                    timeout_s=120,
                )
            else:
                await agents.run(
                    self.c,
                    self.scope,
                    server_id,
                    "proxy.unroute",
                    {"route_id": route_id(env_id)},
                    deployment_id=self.id,
                    timeout_s=60,
                )
        except Exception:
            log.warning("could not restore the previous route", extra={"environment": str(env_id)})

    async def _finish(
        self,
        outcome: str,
        error: str | None,
        stage: str | None,
        env_id: uuid.UUID,
        env_kind: str,
        kind: str,
        previous_id: uuid.UUID | None,
        confirmation_id: uuid.UUID | None,
    ) -> None:
        from deployone.confirmations import service as confirmations

        now = datetime.now(UTC)
        async with self.c.db.sessionmaker() as session:
            d = await DeploymentRepository(session, self.scope).require(self.id, lock=True)
            env = await EnvironmentRepository(session, self.scope).require(env_id, lock=True)
            d.finished_at = now
            if outcome == "live":
                d.status, d.live_at = "live", now
                if previous_id and previous_id != d.id:
                    await session.execute(
                        update(Deployment)
                        .where(Deployment.id == previous_id, Deployment.org_id == self.scope.org_id)
                        .values(status="rolled_back" if kind == "rollback" else "superseded")
                    )
                env.current_deployment_id = d.id
                await session.execute(
                    update(Domain)
                    .where(
                        Domain.org_id == self.scope.org_id,
                        Domain.environment_id == env_id,
                        Domain.status.in_(("pending", "failed")),
                    )
                    .values(
                        status="issuing",
                        status_detail="Waiting for the proxy to obtain a certificate",
                        issuing_since=now,
                    )
                )
            else:
                d.status, d.error, d.failure_stage = "failed", (error or "")[:4000], stage
            record(
                session,
                self.actor,
                f"deployment.{d.status}",
                target_type="deployment",
                target_id=d.id,
                org_id=self.scope.org_id,
                project_id=d.project_id,
                environment=env.name,
                environment_kind=env_kind,
                kind=kind,
                number=d.number,
                replaced=str(previous_id) if previous_id else None,
                stage=stage,
                error=error,
            )
            await session.commit()
            if confirmation_id:
                c = await session.get(Confirmation, confirmation_id)
                if c is not None and c.status == "executing":
                    await confirmations.finish(
                        session,
                        c,
                        ok=outcome == "live",
                        result={"deployment_id": str(d.id), "status": d.status},
                        error=error,
                    )
        from deployone.dashboard.service import invalidate

        await invalidate(self.c, self.scope.org_id)

    async def _prune(self, server_id: uuid.UUID, env_id: uuid.UUID) -> None:
        """Remove stopped containers of older releases beyond RELEASE_KEEP_PREVIOUS (their
        images stay in the registry, so a rollback to them still works)."""
        keep = self.c.settings.release_keep_previous
        async with self.c.db.sessionmaker() as session:
            old = (
                await session.scalars(
                    select(Deployment.container_name)
                    .where(
                        Deployment.org_id == self.scope.org_id,
                        Deployment.environment_id == env_id,
                        Deployment.status.in_(("superseded", "rolled_back")),
                        Deployment.container_name.is_not(None),
                    )
                    .order_by(Deployment.live_at.desc())
                    .offset(keep)
                    .limit(20)
                )
            ).all()
        for name in old:
            if name:
                await self._remove(server_id, name)


async def process(container: Container, deployment_id: uuid.UUID, worker: str) -> str:
    async with container.db.sessionmaker() as session:
        scope = OrgScope(await locate_org(session, Deployment, deployment_id))
    return await Release(container, scope, deployment_id, worker).run()
