"""Queueing operations for server agents and waiting for their results.

The worker calls ``run``: the operation is validated against its parameter model,
stored (secret parts sealed, never in ``params``), the agent is woken, and the call waits
for the agent's result or the operation's expiry. The agent gateway calls ``claim_next``,
``envelope`` and ``complete``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import orjson
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.agents.models import OPS, AgentJob
from deployone.agents.schemas import PARAMS, OpParams
from deployone.agents.signing import signer
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.errors import UpstreamError
from deployone.core.scope import OrgScope, ScopedRepository


class AgentJobRepository(ScopedRepository[AgentJob]):
    model = AgentJob
    noun = "Agent operation"


class AgentOpError(UpstreamError):
    """The agent ran the operation and reported a failure, or never answered in time."""

    code = "agent_operation_failed"


@dataclass(frozen=True)
class AgentResult:
    job_id: uuid.UUID
    ok: bool
    result: dict[str, Any]
    error: str | None

    def require(self) -> dict[str, Any]:
        if not self.ok:
            raise AgentOpError(self.error or "The server agent reported a failure")
        return self.result


def _deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def validate(op: str, params: dict[str, Any]) -> OpParams:
    if op not in OPS:
        raise ValueError(f"unknown agent operation {op!r}")
    return PARAMS[op].model_validate(params)


async def enqueue(
    container: Container,
    session: AsyncSession,
    scope: OrgScope,
    server_id: uuid.UUID,
    op: str,
    params: dict[str, Any],
    *,
    secrets: dict[str, Any] | None = None,
    deployment_id: uuid.UUID | None = None,
    ttl_s: int | None = None,
) -> AgentJob:
    """Store one operation for ``server_id`` and wake its agent. ``params`` plus ``secrets``
    must validate as the operation's parameters; only ``params`` is stored readable."""
    validate(op, _deep_merge(params, secrets or {}))
    now = datetime.now(UTC)
    job = AgentJob(
        id=uuid.uuid4(),
        server_id=server_id,
        deployment_id=deployment_id,
        op=op,
        params=params,
        status="queued",
        created_at=now,
        expires_at=now + timedelta(seconds=ttl_s or container.settings.agent_job_ttl_s),
    )
    job_id = job.id
    if secrets:
        job.sealed_secrets = await container.sealer.seal(
            orjson.dumps(secrets).decode(), f"agent_job:{job_id}"
        )
    AgentJobRepository(session, scope).add(job)
    await session.commit()
    await queue.wake(container.redis, queue.agent_channel(server_id))
    return job


async def wait_for(
    container: Container, scope: OrgScope, job_id: uuid.UUID, op: str, timeout_s: float
) -> AgentResult:
    started = time.perf_counter()
    deadline = time.monotonic() + timeout_s
    while True:
        async with container.db.sessionmaker() as session:
            job = await AgentJobRepository(session, scope).get(job_id)
            if job is None:
                raise AgentOpError("The agent operation disappeared")
            if job.status in ("succeeded", "failed", "expired"):
                ok = job.status == "succeeded"
                metrics.AGENT_JOBS.labels(op, job.status).inc()
                metrics.AGENT_JOB_SECONDS.labels(op).observe(time.perf_counter() - started)
                error = job.error
                if job.status == "expired":
                    error = "The server agent did not pick this up in time. Is the server online?"
                return AgentResult(job.id, ok, job.result or {}, error)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                await session.execute(
                    update(AgentJob)
                    .where(AgentJob.id == job_id, AgentJob.status.in_(("queued", "delivered")))
                    .values(status="expired", finished_at=datetime.now(UTC))
                )
                await session.commit()
                metrics.AGENT_JOBS.labels(op, "timeout").inc()
                return AgentResult(
                    job_id, False, {}, f"The server agent did not finish {op} in {timeout_s:.0f}s"
                )
        await queue.wait(container.redis, queue.job_done_channel(job_id), min(remaining, 5.0))


async def run(
    container: Container,
    scope: OrgScope,
    server_id: uuid.UUID,
    op: str,
    params: dict[str, Any],
    *,
    secrets: dict[str, Any] | None = None,
    deployment_id: uuid.UUID | None = None,
    timeout_s: float = 120.0,
) -> AgentResult:
    """Queue one operation and wait for its result (worker side)."""
    async with container.db.sessionmaker() as session:
        job = await enqueue(
            container,
            session,
            scope,
            server_id,
            op,
            params,
            secrets=secrets,
            deployment_id=deployment_id,
            ttl_s=int(timeout_s) + 30,
        )
        job_id = job.id
    return await wait_for(container, scope, job_id, op, timeout_s)


# --- gateway side ------------------------------------------------------------------------


async def claim_next(
    session: AsyncSession, scope: OrgScope, server_id: uuid.UUID
) -> AgentJob | None:
    """The oldest unexpired operation queued for this server, marked delivered (row-locked,
    so two long-polls of the same agent never receive the same operation)."""
    now = datetime.now(UTC)
    repo = AgentJobRepository(session, scope)
    job = await session.scalar(
        repo.select(
            AgentJob.server_id == server_id,
            AgentJob.status == "queued",
            AgentJob.expires_at > now,
        )
        .order_by(AgentJob.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    job.status = "delivered"
    job.delivered_at = now
    await session.commit()
    return job


async def envelope(container: Container, session: AsyncSession, job: AgentJob) -> dict[str, str]:
    """The signed envelope for one operation, with its sealed parts opened and merged."""
    params = dict(job.params)
    if job.sealed_secrets:
        opened = await container.sealer.open(job.sealed_secrets, f"agent_job:{job.id}")
        params = _deep_merge(params, orjson.loads(opened))
    payload = orjson.dumps(
        {
            "id": str(job.id),
            "server_id": str(job.server_id),
            "op": job.op,
            "params": params,
            "issued_at": int(datetime.now(UTC).timestamp()),
            "expires_at": int(job.expires_at.timestamp()),
        }
    )
    return (await signer(container, session)).envelope(payload)


async def complete(
    container: Container,
    session: AsyncSession,
    scope: OrgScope,
    server_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    ok: bool,
    result: dict[str, Any],
    error: str | None,
) -> bool:
    """Record the agent's result. Only a delivered operation of this server can complete,
    and only once. The sealed parts are dropped: nothing secret outlives delivery."""
    updated = await session.execute(
        update(AgentJob)
        .where(
            AgentJob.id == job_id,
            AgentJob.org_id == scope.org_id,
            AgentJob.server_id == server_id,
            AgentJob.status == "delivered",
        )
        .values(
            status="succeeded" if ok else "failed",
            result=result,
            error=(error or "")[:4000] or None,
            finished_at=datetime.now(UTC),
            sealed_secrets=None,
        )
    )
    await session.commit()
    done = (updated.rowcount or 0) > 0  # type: ignore[attr-defined]
    if done:
        await queue.wake(container.redis, queue.job_done_channel(job_id), ttl_s=600)
    return done


async def expire_stale(session: AsyncSession) -> int:
    """Expire queued operations past their expiry, and drop their sealed parts (worker
    housekeeping, across all organizations: it only ever moves rows to ``expired``)."""
    now = datetime.now(UTC)
    result = await session.execute(
        update(AgentJob)
        .where(AgentJob.status.in_(("queued", "delivered")), AgentJob.expires_at < now)
        .values(status="expired", finished_at=now, sealed_secrets=None)
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def recent_for_deployment(
    session: AsyncSession, scope: OrgScope, deployment_id: uuid.UUID
) -> list[AgentJob]:
    repo = AgentJobRepository(session, scope)
    return list(
        (
            await session.scalars(
                repo.select(AgentJob.deployment_id == deployment_id).order_by(AgentJob.created_at)
            )
        ).all()
    )
