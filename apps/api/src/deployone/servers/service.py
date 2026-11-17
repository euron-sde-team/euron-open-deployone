"""Servers: registration, listing, health, and the agent enrollment tokens.

Only admins register, change or remove servers (acceptance criterion A11). A server's
private SSH key is sealed at rest and never returned; its public key is, so the person can
authorize it on the server.
"""

from __future__ import annotations

import shlex
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from deployone.agents import service as agents
from deployone.audit.service import record
from deployone.core import queue
from deployone.core.container import Container
from deployone.core.errors import AppError, ConflictError
from deployone.core.scope import OrgScope
from deployone.core.security import new_prefixed_secret
from deployone.orgs.access import Member
from deployone.servers.models import Server, ServerAgent
from deployone.servers.repository import AgentRepository, ServerRepository
from deployone.servers.schemas import (
    AgentOut,
    InstallCommand,
    ServerCreate,
    ServerHealth,
    ServerOut,
    ServerUpdate,
)
from deployone.servers.ssh import SSHError, fingerprint, generate_keypair, public_from_private


def key_context(server_id: uuid.UUID) -> str:
    return f"server_ssh_key:{server_id}"


def authorize_command(public_key: str) -> str:
    return (
        "mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo "
        + shlex.quote(public_key)
        + " >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
    )


def agent_online(container: Container, agent: ServerAgent | None) -> bool:
    if agent is None or agent.last_seen_at is None or agent.enrolled_at is None:
        return False
    limit = timedelta(seconds=container.settings.agent_offline_after_s)
    return datetime.now(UTC) - agent.last_seen_at < limit


def to_out(
    container: Container, s: Server, agent: ServerAgent | None, environments: int = 0
) -> ServerOut:
    containers = s.last_health.get("containers") if s.last_health else None
    return ServerOut(
        id=s.id,
        org_id=s.org_id,
        name=s.name,
        host=s.host,
        port=s.port,
        username=s.username,
        key_source=s.key_source,  # type: ignore[arg-type]
        ssh_public_key=s.ssh_public_key,
        authorize_command=authorize_command(s.ssh_public_key),
        host_key_fingerprint=s.host_key_fingerprint,
        status=s.status,  # type: ignore[arg-type]
        status_detail=s.status_detail,
        os_name=s.os_name,
        arch=s.arch,
        docker_version=s.docker_version,
        labels=list(s.labels or []),
        base_domain=s.base_domain,
        agent=AgentOut(
            enrolled=bool(agent and agent.enrolled_at),
            online=agent_online(container, agent),
            version=agent.version if agent else None,
            hostname=agent.hostname if agent else None,
            enrolled_at=agent.enrolled_at if agent else None,
            last_seen_at=agent.last_seen_at if agent else None,
        ),
        environments=environments,
        containers=int(containers) if isinstance(containers, int) else None,
        last_seen_at=s.last_seen_at,
        setup_started_at=s.setup_started_at,
        setup_finished_at=s.setup_finished_at,
        created_at=s.created_at,
    )


async def list_out(container: Container, session: AsyncSession, m: Member) -> list[ServerOut]:
    repo = ServerRepository(session, m.scope)
    rows = await repo.all(order_by=[Server.name])
    ids = [s.id for s in rows]
    agents_by = await AgentRepository(session, m.scope).for_servers(ids)
    envs = await repo.environment_counts(ids)
    return [to_out(container, s, agents_by.get(s.id), envs.get(s.id, 0)) for s in rows]


async def get_out(
    container: Container, session: AsyncSession, m: Member, server_id: uuid.UUID
) -> ServerOut:
    repo = ServerRepository(session, m.scope)
    s = await repo.require(server_id)
    agent = await AgentRepository(session, m.scope).for_server(s.id)
    envs = await repo.environment_counts([s.id])
    return to_out(container, s, agent, envs.get(s.id, 0))


async def create(
    container: Container, session: AsyncSession, m: Member, data: ServerCreate
) -> Server:
    m.require("admin", "Registering a server")
    repo = ServerRepository(session, m.scope)
    if await repo.by_name(data.name):
        raise ConflictError("A server with this name already exists", code="server_name_taken")
    server_id = uuid.uuid4()
    if data.private_key:
        try:
            public = public_from_private(data.private_key)
        except SSHError as exc:
            raise AppError(exc.message, code=exc.code) from exc
        private, source = data.private_key, "provided"
    else:
        pair = generate_keypair(f"deployone@{data.name.replace(' ', '-').lower()}")
        private, public, source = pair.private_openssh, pair.public_openssh, "generated"
    s = Server(
        id=server_id,
        name=data.name.strip(),
        host=data.host,
        port=data.port,
        username=data.username,
        key_source=source,
        ssh_private_key_sealed=await container.sealer.seal(private, key_context(server_id)),
        ssh_public_key=public,
        status="pending",
        status_detail="Add the public key to the server, then verify",
        labels=data.labels,
        base_domain=data.base_domain,
        last_health={},
        created_by=m.user_id,
    )
    repo.add(s)
    record(
        session,
        m.actor,
        "server.created",
        target_type="server",
        target_id=s.id,
        org_id=m.org_id,
        name=s.name,
        host=s.host,
        key_source=source,
        public_key_fingerprint=fingerprint(public),
    )
    await session.commit()
    return s


async def update(session: AsyncSession, m: Member, server_id: uuid.UUID, data: ServerUpdate) -> None:
    m.require("admin", "Changing a server")
    repo = ServerRepository(session, m.scope)
    s = await repo.require(server_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] and changes["name"] != s.name:
        other = await repo.by_name(changes["name"])
        if other and other.id != s.id:
            raise ConflictError("A server with this name already exists", code="server_name_taken")
        s.name = changes["name"].strip()
    if changes.get("labels") is not None:
        s.labels = changes["labels"]
    if "base_domain" in changes:
        s.base_domain = changes["base_domain"]
    record(
        session,
        m.actor,
        "server.updated",
        target_type="server",
        target_id=s.id,
        org_id=m.org_id,
        fields=sorted(changes),
    )
    await session.commit()


async def start_setup(container: Container, session: AsyncSession, m: Member, server_id: uuid.UUID) -> None:
    """Queue the SSH registration (verify, Docker, agent) for the worker."""
    m.require("admin", "Setting up a server")
    s = await ServerRepository(session, m.scope).require(server_id, lock=True)
    if s.status in ("connecting", "installing") and s.setup_claimed_by:
        raise ConflictError("The setup of this server is already running", code="setup_running")
    s.status = "connecting"
    s.status_detail = "Waiting for a worker to connect over SSH"
    s.setup_claimed_by = None
    s.setup_started_at = None
    s.setup_finished_at = None
    record(
        session,
        m.actor,
        "server.setup_requested",
        target_type="server",
        target_id=s.id,
        org_id=m.org_id,
    )
    await session.commit()
    await queue.wake(container.redis, queue.WORKER)


async def issue_enrollment(
    container: Container, session: AsyncSession, s: Server
) -> tuple[str, datetime]:
    """A new one-time enrollment token for ``s``. The previous agent credential is revoked
    in the same transaction: a re-registered server always gets a fresh agent identity."""
    token, hashed = new_prefixed_secret("d1e_")
    expires = datetime.now(UTC) + timedelta(seconds=container.settings.agent_enrollment_ttl_s)
    repo = AgentRepository(session, OrgScope(s.org_id))
    agent = await repo.for_server(s.id)
    if agent is None:
        agent = repo.add(ServerAgent(server_id=s.id))
    agent.enrollment_token_hash = hashed
    agent.enrollment_expires_at = expires
    agent.secret_hash = None
    agent.enrolled_at = None
    await session.flush()
    return token, expires


async def install_command(
    container: Container, session: AsyncSession, m: Member, server_id: uuid.UUID
) -> InstallCommand:
    """The manual path (acceptance criterion A12): one command run as root on the server
    installs Docker if needed and the agent, which then enrolls by itself."""
    m.require("admin", "Installing an agent")
    s = await ServerRepository(session, m.scope).require(server_id, lock=True)
    token, expires = await issue_enrollment(container, session, s)
    s.status = "installing"
    s.status_detail = "Waiting for the agent installed by the one-line command to enroll"
    record(
        session,
        m.actor,
        "server.install_command_issued",
        target_type="server",
        target_id=s.id,
        org_id=m.org_id,
        expires_at=expires,
    )
    await session.commit()
    url = f"{container.settings.agent_gateway_url.rstrip('/')}/agent/v1/install.sh?token={token}"
    return InstallCommand(command=f"curl -fsSL {shlex.quote(url)} | sh", expires_at=expires)


async def delete(container: Container, session: AsyncSession, m: Member, server_id: uuid.UUID) -> None:
    m.require("admin", "Removing a server")
    repo = ServerRepository(session, m.scope)
    s = await repo.require(server_id)
    used = (await repo.environment_counts([s.id])).get(s.id, 0)
    if used:
        raise ConflictError(
            f"{used} environment(s) deploy to this server. Move or delete them first",
            code="server_in_use",
        )
    record(
        session,
        m.actor,
        "server.deleted",
        target_type="server",
        target_id=s.id,
        org_id=m.org_id,
        name=s.name,
    )
    await repo.delete(s)
    await session.commit()


async def health(
    container: Container, session: AsyncSession, m: Member, server_id: uuid.UUID, *, live: bool
) -> ServerHealth:
    s = await ServerRepository(session, m.scope).require(server_id)
    agent = await AgentRepository(session, m.scope).for_server(s.id)
    online = agent_online(container, agent)
    docker = dict(s.last_health or {})
    checked = False
    if live and online:
        result = await agents.run(container, m.scope, s.id, "docker.info", {}, timeout_s=15)
        if result.ok:
            docker, checked = result.result, True
            s.last_health = {**docker, "checked_at": datetime.now(UTC).isoformat()}
            if docker.get("server_version"):
                s.docker_version = str(docker["server_version"])
            await session.commit()
    return ServerHealth(
        server_id=s.id,
        status=s.status,  # type: ignore[arg-type]
        agent_online=online,
        checked_live=checked,
        docker=docker,
        last_seen_at=s.last_seen_at,
    )

