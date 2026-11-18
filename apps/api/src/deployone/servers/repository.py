"""The only code that queries ``servers`` and ``server_agents`` (always tenant-scoped,
except the agent-credential lookups the gateway needs before it knows the tenant: those
match a hash that only the agent holds the preimage of)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.core.scope import ScopedRepository
from deployone.projects.models import Environment
from deployone.servers.models import Server, ServerAgent


class ServerRepository(ScopedRepository[Server]):
    model = Server
    noun = "Server"

    async def by_name(self, name: str) -> Server | None:
        return await self.session.scalar(self.select(func.lower(Server.name) == name.lower()))

    async def environment_counts(self, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not ids:
            return {}
        rows = await self.session.execute(
            select(Environment.server_id, func.count())
            .where(Environment.org_id == self.scope.org_id, Environment.server_id.in_(ids))
            .group_by(Environment.server_id)
        )
        return {k: int(v) for k, v in rows.all()}


class AgentRepository(ScopedRepository[ServerAgent]):
    model = ServerAgent
    noun = "Agent"

    async def for_server(self, server_id: uuid.UUID) -> ServerAgent | None:
        return await self.session.scalar(self.select(ServerAgent.server_id == server_id))

    async def for_servers(self, ids: list[uuid.UUID]) -> dict[uuid.UUID, ServerAgent]:
        if not ids:
            return {}
        rows = await self.session.scalars(self.select(ServerAgent.server_id.in_(ids)))
        return {a.server_id: a for a in rows.all()}


async def agent_by_enrollment(session: AsyncSession, token_hash: str) -> ServerAgent | None:
    """Gateway only: the agent row whose unexpired enrollment token hashes to this."""
    return await session.scalar(
        select(ServerAgent)
        .where(
            ServerAgent.enrollment_token_hash == token_hash,
            ServerAgent.enrollment_expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )


async def agent_by_secret(
    session: AsyncSession, agent_id: uuid.UUID, secret_hash: str
) -> ServerAgent | None:
    """Gateway only: the enrolled agent with this id whose secret hashes to this."""
    return await session.scalar(
        select(ServerAgent).where(
            ServerAgent.id == agent_id,
            ServerAgent.secret_hash == secret_hash,
            ServerAgent.enrolled_at.is_not(None),
        )
    )


async def claim_setup(session: AsyncSession, worker: str) -> uuid.UUID | None:
    """Worker only: claim one server waiting for its SSH setup (row-locked, skip locked)."""
    server_id = await session.scalar(
        select(Server.id)
        .where(Server.status == "connecting", Server.setup_claimed_by.is_(None))
        .order_by(Server.updated_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if server_id is None:
        return None
    await session.execute(
        update(Server)
        .where(Server.id == server_id)
        .values(setup_claimed_by=worker, setup_started_at=datetime.now(UTC))
    )
    await session.commit()
    return uuid.UUID(str(server_id))


async def fail_stale_setups(session: AsyncSession, older_than: timedelta) -> int:
    """Worker housekeeping: a setup claimed by a worker that died."""
    cutoff = datetime.now(UTC) - older_than
    result = await session.execute(
        update(Server)
        .where(
            Server.setup_claimed_by.is_not(None),
            Server.setup_started_at < cutoff,
            Server.status.in_(("connecting", "installing")),
        )
        .values(
            status="failed",
            status_detail="The setup was interrupted (its worker stopped). Run it again",
            setup_claimed_by=None,
        )
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def mark_offline(session: AsyncSession, offline_after: timedelta) -> int:
    """Worker housekeeping: ready servers whose agent stopped sending heartbeats."""
    cutoff = datetime.now(UTC) - offline_after
    result = await session.execute(
        update(Server)
        .where(Server.status == "ready", Server.last_seen_at < cutoff)
        .values(status="offline", status_detail="No heartbeat from the agent")
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
