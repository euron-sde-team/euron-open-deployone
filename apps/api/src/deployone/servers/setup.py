"""Registering a server over SSH (acceptance criterion A1). Runs in the worker.

1. Connect with the server's key; record the host key on first contact, pin it after.
2. Detect the operating system, architecture and whether DeployOne runs as root.
3. Docker: install it if missing (the distribution's package on Alpine, Docker's official
   script elsewhere), let it pull from the configured registry, start it, wait for it.
4. Health check: ``docker info`` answers, and reports a version.
5. Install the agent: copy the binary over SFTP, write its configuration with a one-time
   enrollment token, (re)start it under systemd, OpenRC, or in the background.
6. Wait for the agent to enroll, then have it start the reverse proxy (``proxy.ensure``).

Every step is written to the server's setup log stream as it happens, redacted (the
enrollment token never appears), and archived when the setup ends.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
import uuid
from datetime import UTC, datetime
from pathlib import Path

from deployone.agents import service as agents
from deployone.agents.proxy import proxy_settings
from deployone.audit.service import SYSTEM, record
from deployone.core import metrics
from deployone.core.container import Container
from deployone.core.errors import NotFoundError
from deployone.core.scope import OrgScope, locate_org
from deployone.logs import streams
from deployone.logs.redaction import Redactor
from deployone.servers import scripts
from deployone.servers.models import Server
from deployone.servers.repository import AgentRepository, ServerRepository
from deployone.servers.service import issue_enrollment, key_context
from deployone.servers.ssh import Shell, SSHError, connect, fingerprint

log = logging.getLogger("deployone.setup")

ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class SetupFailedError(Exception):
    def __init__(self, message: str, code: str = "setup_failed") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class SetupLog:
    def __init__(self, container: Container, server_id: uuid.UUID, redactor: Redactor) -> None:
        self.container = container
        self.server_id = server_id
        self.redactor = redactor

    async def line(self, text: str, stream: str = "stdout") -> None:
        await streams.append(
            self.container.redis,
            "setup",
            self.server_id,
            text.splitlines() or [""],
            stream=stream,
            redactor=self.redactor,
            maxlen=self.container.settings.log_stream_max_lines,
            ttl_s=self.container.settings.log_stream_ttl_s,
        )

    async def step(self, text: str) -> None:
        await self.line(f"==> {text}", "system")


async def _status(
    container: Container, server_id: uuid.UUID, scope: OrgScope, **values: object
) -> None:
    async with container.db.sessionmaker() as session:
        s = await ServerRepository(session, scope).require(server_id)
        for k, v in values.items():
            setattr(s, k, v)
        await session.commit()


async def _sh(
    shell: Shell,
    out: SetupLog,
    command: str,
    *,
    sudo: bool,
    timeout_s: float | None = None,
    echo: bool = True,
) -> str:
    wrapped = f"sh -c {shlex.quote(command)}"
    if sudo:
        wrapped = f"sudo -n {wrapped}"
    result = await shell.run(wrapped, timeout_s=timeout_s)
    shown = result.output if echo or not result.ok else ""
    for row in shown.splitlines()[-80:]:
        await out.line(row, "stdout" if result.ok else "stderr")
    if not result.ok:
        raise SetupFailedError(
            f"A setup command failed with exit status {result.exit_status}: "
            + (result.output.splitlines()[-1] if result.output else "no output"),
            "command_failed",
        )
    return result.stdout


async def run_setup(container: Container, server_id: uuid.UUID) -> str:
    """Run the whole registration for one claimed server. Returns the final status."""
    settings = container.settings
    async with container.db.sessionmaker() as session:
        try:
            scope = OrgScope(await locate_org(session, Server, server_id))
        except NotFoundError:
            return "missing"
    async with container.db.sessionmaker() as session:
        s = await ServerRepository(session, scope).require(server_id)
        private_key = await container.sealer.open(s.ssh_private_key_sealed, key_context(s.id))
        host, port, username, known = s.host, s.port, s.username, s.host_key
        token, _ = await issue_enrollment(container, session, s)
        await session.commit()
    out = SetupLog(container, server_id, Redactor({"enrollment-token": token}))
    await container.redis.delete(
        streams.key("setup", server_id), streams.done_key("setup", server_id)
    )
    status, detail = "failed", ""
    try:
        await out.step(f"Connecting to {username}@{host}:{port}")
        async with connect(
            host=host,
            port=port,
            username=username,
            private_key=private_key,
            known_host_key=known,
            connect_timeout_s=settings.ssh_connect_timeout_s,
            command_timeout_s=settings.ssh_command_timeout_s,
            allow_private=settings.server_allow_private,
        ) as shell:
            fp = fingerprint(shell.host_key)
            await out.line(f"Connected. Host key {fp}" + (" (pinned)" if known else " (recorded)"))
            await _status(
                container,
                server_id,
                scope,
                host_key=shell.host_key,
                host_key_fingerprint=fp,
                status="installing",
                status_detail="Connected over SSH, preparing Docker",
            )
            await out.step("Detecting the operating system")
            facts = (await _sh(shell, out, scripts.DETECT, sudo=False, echo=False)).splitlines()
            kernel, machine, os_name, uid = ([*facts, "", "", "", ""])[:4]
            who = "root" if uid.strip() == "0" else f"uid {uid.strip()}, using sudo"
            await out.line(f"{os_name.strip()} ({kernel.strip()} {machine.strip()}), as {who}")
            if kernel.strip() != "Linux":
                raise SetupFailedError(
                    f"DeployOne needs a Linux server, this is {kernel}", "unsupported_os"
                )
            arch = ARCH.get(machine.strip())
            if arch is None:
                raise SetupFailedError(f"Unsupported architecture {machine}", "unsupported_arch")
            sudo = uid.strip() != "0"
            if sudo:
                probe = await shell.run("sudo -n true")
                if not probe.ok:
                    raise SetupFailedError(
                        f"{username} is not root and cannot use sudo without a password",
                        "no_privileges",
                    )
            await _status(container, server_id, scope, os_name=os_name.strip()[:120], arch=arch)

            await out.step("Checking Docker")
            state = (await _sh(shell, out, scripts.DOCKER_STATE, sudo=sudo)).strip()
            if state == "missing":
                await out.step("Installing Docker")
                await _sh(shell, out, scripts.install_docker(), sudo=sudo, timeout_s=900)
            restart = False
            if settings.registry_insecure:
                await out.step(f"Allowing image pulls from {settings.registry_host}")
                written = await _sh(
                    shell,
                    out,
                    scripts.configure_registry(settings.registry_host, True),
                    sudo=sudo,
                )
                restart = written.strip() == "written" and state == "running"
            if state != "running" or restart:
                await out.step("Starting the Docker daemon")
                start = ("RESTART=1\n" if restart else "") + scripts.START_DOCKER
                await _sh(shell, out, start, sudo=sudo, timeout_s=120)

            await out.step("Health-checking Docker")
            info = json.loads(
                await _sh(shell, out, scripts.DOCKER_INFO, sudo=sudo, echo=False) or "{}"
            )
            version = str(info.get("ServerVersion") or "")
            if not version:
                raise SetupFailedError(
                    "docker info did not report a server version", "docker_unhealthy"
                )
            await out.line(
                f"Docker {version}, storage driver {info.get('Driver')}, "
                f"{info.get('NCPU')} CPUs, {int(info.get('MemTotal') or 0) // (1024 * 1024)} MiB"
            )
            await _status(
                container,
                server_id,
                scope,
                docker_version=version[:64],
                status_detail="Docker is healthy, installing the agent",
            )

            await out.step("Installing the DeployOne agent")
            binary = Path(settings.agent_binaries_dir) / f"deployone-agent-linux-{arch}"
            if not binary.is_file():
                raise SetupFailedError(
                    f"The agent binary for linux/{arch} is not in AGENT_BINARIES_DIR",
                    "agent_missing",
                )
            tmp_bin = f"/tmp/deployone-agent-{uuid.uuid4().hex[:8]}"  # noqa: S108 on the server, moved into place at once
            tmp_cfg = f"/tmp/deployone-agent-{uuid.uuid4().hex[:8]}.json"  # noqa: S108 written 0600
            await shell.write_file(tmp_bin, binary.read_bytes(), 0o755)
            config = scripts.agent_config(
                gateway_url=settings.agent_gateway_url,
                enrollment_token=token,
                server_id=str(server_id),
                allowed_registries=[settings.registry_host],
            )
            await shell.write_file(tmp_cfg, config.encode(), 0o600)
            await _sh(
                shell,
                out,
                f"set -e; mkdir -p /etc/deployone; install -m 0755 {tmp_bin} {scripts.AGENT_BIN}; "
                f"install -m 0600 {tmp_cfg} {scripts.AGENT_CONFIG}; rm -f {tmp_bin} {tmp_cfg}",
                sudo=sudo,
            )
            how = (await _sh(shell, out, scripts.start_agent(), sudo=sudo)).strip().splitlines()
            await out.line(f"Agent started ({how[-1] if how else 'unknown'})")

        await out.step("Waiting for the agent to enroll")
        deadline = asyncio.get_running_loop().time() + settings.server_ready_timeout_s
        while True:
            async with container.db.sessionmaker() as session:
                agent = await AgentRepository(session, scope).for_server(server_id)
                if agent is not None and agent.enrolled_at is not None:
                    await out.line(f"Agent {agent.version} enrolled from {agent.hostname}")
                    break
            if asyncio.get_running_loop().time() > deadline:
                raise SetupFailedError(
                    "The agent did not enroll. Can the server reach AGENT_GATEWAY_URL "
                    f"({settings.agent_gateway_url})?",
                    "agent_not_enrolled",
                )
            await asyncio.sleep(1)

        await out.step("Starting the reverse proxy")
        result = await agents.run(
            container,
            scope,
            server_id,
            "proxy.ensure",
            {"proxy": proxy_settings(settings)},
            timeout_s=300,
        )
        detail_proxy = result.require()
        await out.line(
            f"Proxy {detail_proxy.get('image', '')} running ({detail_proxy.get('state', 'ok')})"
        )
        status, detail = "ready", "Docker, agent and proxy are running"
        await out.step("Server ready")
        metrics.SERVER_SETUPS.labels("ready").inc()
    except (SSHError, SetupFailedError, agents.AgentOpError) as exc:
        message = getattr(exc, "message", str(exc))
        detail = message
        await out.line(f"Setup failed: {message}", "stderr")
        metrics.SERVER_SETUPS.labels(getattr(exc, "code", "failed")).inc()
    except Exception as exc:
        log.exception("server setup crashed", extra={"server_id": str(server_id)})
        detail = f"Unexpected error during setup: {type(exc).__name__}"
        await out.line(detail, "stderr")
        metrics.SERVER_SETUPS.labels("error").inc()
    await streams.mark_done(container.redis, "setup", server_id)
    log_key, _ = await streams.archive(container.redis, container.storage, "setup", server_id)
    async with container.db.sessionmaker() as session:
        s = await ServerRepository(session, scope).require(server_id)
        s.status = status
        s.status_detail = detail[:2000]
        s.setup_finished_at = datetime.now(UTC)
        s.setup_claimed_by = None
        s.setup_log_key = log_key
        if status == "ready":
            s.last_seen_at = s.last_seen_at or datetime.now(UTC)
        record(
            session,
            SYSTEM,
            "server.ready" if status == "ready" else "server.setup_failed",
            target_type="server",
            target_id=server_id,
            org_id=scope.org_id,
            detail=detail,
        )
        await session.commit()
    return status
