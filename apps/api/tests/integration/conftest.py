"""Integration harness: the real API and the real agent gateway, served by uvicorn on
threads, against real Postgres and Redis, a mock GitHub served the same way, and (for the
``deploy`` tests) the real build daemon, registry, ACME test CA and test server running in
Compose (scripts/test-db.sh starts them).

Isolation: the suite drops and recreates its own database (``TEST_DATABASE_URL``, whose
name must contain "test") and uses its own Redis index (``TEST_REDIS_URL``).
"""

from __future__ import annotations

import asyncio
import base64
import os
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
import redis.asyncio as aioredis
import uvicorn
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from deployone.core.config import Settings

ROOT = Path(__file__).resolve().parents[4]
TEST_DB = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://deployone:deployone@localhost:6242/deployone_test",
)
TEST_REDIS = os.environ.get("TEST_REDIS_URL", "redis://localhost:6279/15")
ADMIN = {"email": "admin@example.test", "password": "Admin-Pass-123"}
MOCK_TOKEN = "test-only-github-token-0001"
PASSWORD = "User-Pass-123"


def env_file() -> dict[str, str]:
    path = ROOT / "deploy/compose/.env"
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                out[k] = v
    return out


def reachable(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def _guard(url: str) -> None:
    parsed = urlparse(url.replace("+asyncpg", ""))
    if "test" not in (parsed.path or ""):
        raise RuntimeError(f"refusing {parsed.path!r}: the test database name must contain 'test'")
    if (
        parsed.hostname not in ("localhost", "127.0.0.1", "postgres")
        and os.environ.get("ALLOW_REMOTE_TEST_DB") != "true"
    ):
        raise RuntimeError("refusing a non-local test database (set ALLOW_REMOTE_TEST_DB=true)")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Served:
    """An ASGI app served by uvicorn on a thread, with its own event loop."""

    def __init__(self, app: Any, host: str = "127.0.0.1") -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(
            app, host=host, port=self.port, log_level="warning", ws="websockets-sansio"
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> Served:
        self.thread.start()
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                if httpx.get(self.url + "/healthz", timeout=1).status_code < 500:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError(f"server on {self.url} did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=15)


class WorkerThread:
    """``deployone worker`` on a thread with its own loop and container."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.stop_event: asyncio.Event | None = None

    def _run(self) -> None:
        from deployone.core.container import Container
        from deployone.worker import Worker

        asyncio.set_event_loop(self.loop)

        async def main() -> None:
            self.stop_event = asyncio.Event()
            c = Container.build(self.settings)
            try:
                await Worker(c, self.settings, name="test-worker").serve(self.stop_event)
            finally:
                await c.close()

        self.loop.run_until_complete(main())

    def start(self) -> WorkerThread:
        self.thread.start()
        return self

    def stop(self) -> None:
        if self.stop_event is not None:
            self.loop.call_soon_threadsafe(self.stop_event.set)
        self.thread.join(timeout=60)


@pytest.fixture(scope="session")
async def database() -> AsyncIterator[str]:
    """A fresh database built by the migrations (so they are tested on every run)."""
    _guard(TEST_DB)
    admin_url = TEST_DB.rsplit("/", 1)[0] + "/postgres"
    name = TEST_DB.rsplit("/", 1)[1]
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()
    from deployone.migrations.runner import upgrade

    await asyncio.to_thread(upgrade, TEST_DB)
    yield TEST_DB


@pytest.fixture(scope="session")
def mock_github(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Served]:
    from deployone.mockgithub.app import create_app

    port = free_port()
    app = create_app(
        str(tmp_path_factory.mktemp("mockgithub")), f"http://127.0.0.1:{port}", MOCK_TOKEN
    )
    served = Served(app)
    served.port, served.url = port, f"http://127.0.0.1:{port}"
    served.server.config.port = port
    yield served.start()
    served.stop()


def make_settings(database: str, tmp_path: Path, mock_url: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "database_url": database,
        "redis_url": TEST_REDIS,
        "session_secret": "test-only-session-secret-with-32-plus-bytes",
        "local_master_key": "test-only-master-key-with-32-plus-bytes-ok",
        "local_storage_dir": str(tmp_path / "objects"),
        "work_dir": str(tmp_path / "work"),
        "login_rpm_per_ip": 10_000,
        "enroll_rpm_per_ip": 10_000,
        "webhook_rpm": 10_000,
        "github_api_url": mock_url,
        "github_cache_ttl_s": 60,
        "key_mode": os.environ.get("TEST_KEY_MODE", "local"),
        "storage": os.environ.get("TEST_STORAGE", "local"),
        "aws_endpoint_url": os.environ.get("TEST_AWS_ENDPOINT"),
        "s3_force_path_style": True,
        "kms_key_id": os.environ.get("TEST_KMS_KEY_ID", "alias/deployone-local"),
        "objects_bucket": os.environ.get("TEST_OBJECTS_BUCKET", "deployone-local-objects"),
        "builder_docker_host": "tcp://localhost:6237",
        "builder_cert_dir": str(ROOT / "apps/api/.data/builder-certs"),
        "registry_host": "registry:5000",
        "registry_insecure": True,
        "acme_directory_url": "https://pebble-short:14000/dir",
        "acme_email": "ops@example.test",
        "acme_ca_bundle_file": str(ROOT / "deploy/compose/acme/pebble-minica.pem"),
        "acme_cert_duration_hours": 1,
        "agent_binaries_dir": str(ROOT / "apps/api/.data/agent-bin"),
        "worker_poll_interval_s": 0.5,
        "agent_heartbeat_s": 3,
        "release_health_timeout_s": 20,
        "domain_check_interval_s": 15,
        "certificate_wait_s": 120,
    }
    values.update(overrides)
    return Settings(**values)


async def reset(database: str) -> None:
    """Empty every table except the append-only audit log, and the Redis DB."""
    engine = create_async_engine(database)
    async with engine.begin() as conn:
        tables = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename NOT IN ('alembic_version', 'audit_logs')"
                )
            )
        ).scalars()
        names = ", ".join(f'"{t}"' for t in tables)
        if names:
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    await engine.dispose()
    r = aioredis.Redis.from_url(TEST_REDIS)
    await r.flushdb()
    await r.aclose()


async def bootstrap_admin(database: str) -> None:
    from deployone.audit.service import Actor
    from deployone.core.db import Database
    from deployone.core.security import hash_password
    from deployone.orgs import service as orgs
    from deployone.orgs.models import User

    db = Database(database, pool_size=1, max_overflow=0)
    async with db.sessionmaker() as session:
        user = User(
            email=ADMIN["email"],
            name="Admin",
            role="user",
            password_hash=hash_password(ADMIN["password"]),
        )
        session.add(user)
        await session.flush()
        await orgs.create_for(session, user, "Acme", Actor(user.id, user.email, "admin"))
        await session.commit()
    await db.dispose()


async def login(base_url: str, creds: dict[str, str] = ADMIN) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=base_url, timeout=180)
    resp = await client.post("/api/v1/auth/login", json=creds)
    assert resp.status_code == 200, resp.text
    client.headers["authorization"] = f"Bearer {resp.json()['session_token']}"
    return client


@dataclass
class Stack:
    """The running API and gateway, a signed-in admin of org "Acme", and helpers."""

    api_url: str
    gateway_url: str
    settings: Settings
    client: httpx.AsyncClient
    mock_url: str
    org_id: str
    extras: dict[str, Any] = field(default_factory=dict)

    async def ok(
        self,
        method: str,
        path: str,
        json: Any = None,
        status: int | None = None,
        client: httpx.AsyncClient | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        c = client or self.client
        resp = await c.request(method, path, json=json, params=params)
        expected = status or (201 if method == "POST" and resp.status_code == 201 else 200)
        assert resp.status_code == expected, f"{method} {path}: {resp.status_code} {resp.text}"
        if not resp.content:
            return None
        if "json" not in resp.headers.get("content-type", ""):
            return resp.content
        return resp.json()

    async def err(
        self,
        method: str,
        path: str,
        json: Any = None,
        status: int = 400,
        client: httpx.AsyncClient | None = None,
        params: dict[str, Any] | None = None,
    ) -> str:
        body = await self.ok(method, path, json, status=status, client=client, params=params)
        return str(body["error"]["code"])

    async def user(
        self, role: str, email: str | None = None, org_id: str | None = None
    ) -> tuple[httpx.AsyncClient, str]:
        email = email or f"{role}-{time.monotonic_ns()}@example.test"
        await self.ok(
            "POST",
            f"/api/v1/orgs/{org_id or self.org_id}/members",
            {"email": email, "role": role, "name": "Test User", "password": PASSWORD},
            status=201,
        )
        client = await login(self.api_url, {"email": email, "password": PASSWORD})
        me = (await client.get("/api/v1/auth/me")).json()
        return client, str(me["id"])

    async def server(self, **changes: Any) -> dict[str, Any]:
        body = {
            "org_id": self.org_id,
            "name": f"edge-{time.monotonic_ns() % 100000}",
            "host": "203.0.113.10",
            **changes,
        }
        return dict(await self.ok("POST", "/api/v1/servers", body, status=201))

    async def project(self, name: str = "Shop") -> dict[str, Any]:
        return dict(
            await self.ok(
                "POST", "/api/v1/projects", {"org_id": self.org_id, "name": name}, status=201
            )
        )

    async def environment(
        self,
        project_id: str,
        server_id: str,
        name: str = "staging",
        kind: str = "staging",
        **changes: Any,
    ) -> dict[str, Any]:
        body = {
            "name": name,
            "kind": kind,
            "server_id": server_id,
            "health_path": "/healthz",
            **changes,
        }
        return dict(
            await self.ok("POST", f"/api/v1/projects/{project_id}/environments", body, status=201)
        )

    async def connect_github(self) -> None:
        await self.ok(
            "PUT", "/api/v1/github/connection", {"org_id": self.org_id, "token": MOCK_TOKEN}
        )

    async def audit(self, **params: Any) -> list[dict[str, Any]]:
        return list(
            (
                await self.ok(
                    "GET", "/api/v1/audit", params={"org_id": self.org_id, "limit": 200, **params}
                )
            )["items"]
        )


@pytest.fixture
def settings_overrides() -> dict[str, Any]:
    return {}


async def _stack(
    database: str,
    tmp_path: Path,
    mock_github: Served,
    overrides: dict[str, Any],
    *,
    with_worker: bool,
) -> AsyncIterator[Stack]:
    from deployone.gateway.app import create_gateway_app
    from deployone.main import create_app

    await reset(database)
    await bootstrap_admin(database)
    gateway_port = free_port()
    settings = make_settings(
        database,
        tmp_path,
        mock_github.url,
        agent_gateway_url=f"http://host.docker.internal:{gateway_port}",
        **overrides,
    )
    api = Served(create_app(settings))
    gateway = Served(create_gateway_app(settings), host="0.0.0.0")  # noqa: S104 the test server's agent connects from a container
    gateway.port, gateway.url = gateway_port, f"http://127.0.0.1:{gateway_port}"
    gateway.server.config.port = gateway_port
    api.start()
    gateway.start()
    settings.webhook_base_url = api.url
    worker = WorkerThread(settings).start() if with_worker else None
    client = await login(api.url)
    org_id = (await client.get("/api/v1/orgs")).json()[0]["id"]
    try:
        yield Stack(api.url, gateway.url, settings, client, mock_github.url, org_id)
    finally:
        await client.aclose()
        if worker:
            worker.stop()
        gateway.stop()
        api.stop()


@pytest.fixture
async def stack(
    database: str, tmp_path: Path, mock_github: Served, settings_overrides: dict[str, Any]
) -> AsyncIterator[Stack]:
    """API and gateway, no worker (nothing runs on its own)."""
    async for s in _stack(database, tmp_path, mock_github, settings_overrides, with_worker=False):
        yield s


def demo_private_key() -> str:
    raw = env_file().get("DEPLOYONE_DEMO_SSH_PRIVATE_KEY", "")
    return base64.b64decode(raw).decode() if raw else ""


__all__ = [
    "ADMIN",
    "MOCK_TOKEN",
    "PASSWORD",
    "ROOT",
    "Served",
    "Stack",
    "WorkerThread",
    "login",
    "reachable",
]
