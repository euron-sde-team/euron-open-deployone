"""``deployone seed``: the Northwind Labs demo, built for real (acceptance criterion A13).

Nothing here inserts a finished deployment. The seed registers the demo server over SSH
(Docker started, agent and proxy installed by the worker), connects GitHub, creates the
projects, and then drives real builds and releases through the same services the API
uses, waiting for the worker each time:

* Storefront staging: build #1 live; a push (a real signed webhook) releases #2; a
  production release of #2 through the two-step confirmation; a push whose container
  never becomes healthy fails while #2 keeps serving; a fix goes live.
* Status page staging: #1 live; a push whose Dockerfile fails to build; a fix; then a
  one-click rollback to #1.
* A production release of the latest Storefront build, prepared and left pending, so the
  Approvals view shows one awaiting its author's confirmation.

Idempotent: a second run finds the organization and prints the logins.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

import httpx
from sqlalchemy import select

from deployone.audit.service import Actor
from deployone.builds.models import Build
from deployone.confirmations import service as confirmations
from deployone.confirmations.schemas import ConfirmationCreate
from deployone.core.config import get_settings
from deployone.core.container import Container
from deployone.core.db import import_all_models
from deployone.core.security import hash_password
from deployone.deployments import service as deployments
from deployone.deployments.models import FINISHED_DEPLOYMENT_STATUSES, Deployment
from deployone.domains import service as domains
from deployone.github import service as github
from deployone.github.schemas import RepositoryConnect
from deployone.orgs import service as orgs
from deployone.orgs.access import Member
from deployone.orgs.models import Membership, Organization, User
from deployone.projects import service as projects
from deployone.projects.schemas import EnvironmentCreate, ProjectCreate
from deployone.servers import service as servers
from deployone.servers.models import Server
from deployone.servers.schemas import ServerCreate
from deployone.variables import service as variables
from deployone.variables.schemas import VariableIn

log = logging.getLogger("deployone.seed")
ORG = "Northwind Labs"
PEOPLE = [
    ("priya.raman@northwind.example", "Priya Raman", "admin"),
    ("daniel.okafor@northwind.example", "Daniel Okafor", "deployer"),
    ("lena.fischer@northwind.example", "Lena Fischer", "viewer"),
]


def say(text: str) -> None:
    print(f"  {text}", flush=True)


async def _member(c: Container, session: Any, email: str, org_id: uuid.UUID) -> Member:
    user = await orgs.user_by_email(session, email)
    assert user is not None
    m = await session.get(Membership, (org_id, user.id))
    return Member(user, org_id, m.role, Actor(user.id, user.email, m.role))


async def wait_deployment(c: Container, deployment_id: uuid.UUID, timeout_s: float = 600) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        async with c.db.sessionmaker() as session:
            d = await session.get(Deployment, deployment_id)
            assert d is not None
            if d.status in FINISHED_DEPLOYMENT_STATUSES:
                return d.status
        await asyncio.sleep(1.5)
    raise RuntimeError(f"deployment {deployment_id} did not finish in {timeout_s}s")


async def wait_server(c: Container, server_id: uuid.UUID, timeout_s: float = 600) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        async with c.db.sessionmaker() as session:
            s = await session.get(Server, server_id)
            assert s is not None
            if s.status in ("ready", "failed"):
                return s.status
        await asyncio.sleep(1.5)
    raise RuntimeError("the demo server did not finish its setup")


async def latest_deployment(c: Container, environment_id: uuid.UUID, after: float) -> uuid.UUID:
    """The deployment a webhook created for this environment (waits for it)."""
    from datetime import UTC, datetime

    since = datetime.fromtimestamp(after, UTC)
    for _ in range(120):
        async with c.db.sessionmaker() as session:
            d = await session.scalar(
                select(Deployment)
                .where(Deployment.environment_id == environment_id, Deployment.created_at >= since)
                .order_by(Deployment.created_at.desc())
            )
            if d is not None:
                return d.id
        await asyncio.sleep(0.5)
    raise RuntimeError("the push did not create a deployment (is the webhook reaching the API?)")


async def run() -> None:
    settings = get_settings()
    import_all_models()
    c = Container.build(settings)
    try:
        await _run(c)
    finally:
        await c.close()


async def _run(c: Container) -> None:
    s = c.settings
    async with c.db.sessionmaker() as session:
        existing = await session.scalar(select(Organization).where(Organization.name == ORG))
        if existing is not None:
            say(f"{ORG} already exists; nothing to do")
            _print_logins(s.demo_password)
            return
        print(
            "Seeding the Northwind Labs demo (real builds and releases; a few minutes)", flush=True
        )
        users: dict[str, User] = {}
        for email, name, _ in PEOPLE:
            u = User(
                email=email, name=name, role="user", password_hash=hash_password(s.demo_password)
            )
            session.add(u)
            users[email] = u
        await session.flush()
        admin = users[PEOPLE[0][0]]
        org = await orgs.create_for(session, admin, ORG, Actor(admin.id, admin.email, "admin"))
        for email, _, role in PEOPLE[1:]:
            session.add(Membership(org_id=org.id, user_id=users[email].id, role=role))
        await session.commit()
        org_id = org.id
        priya = await _member(c, session, PEOPLE[0][0], org_id)
        await _member(c, session, PEOPLE[1][0], org_id)

        say("connecting GitHub")
        await github.connect(c, session, priya, s.demo_github_token)

        server_ids = []
        for spec in s.demo_servers:
            name, _, address = spec.partition("=")
            host, _, port = address.partition(":")
            say(f"registering {name} ({host}) over SSH")
            srv = await servers.create(
                c,
                session,
                priya,
                ServerCreate(
                    org_id=org_id,
                    name=name,
                    host=host,
                    port=int(port or 22),
                    private_key=s.demo_private_key,
                    labels=["eu-west", "production"] if name == "edge-1" else ["eu-west"],
                    base_domain="apps.northwind.test",
                ),
            )
            await servers.start_setup(c, session, priya, srv.id)
            server_ids.append(srv.id)
    for sid in server_ids:
        status = await wait_server(c, sid)
        say(f"server setup: {status}")
        if status != "ready":
            raise RuntimeError("the demo server setup failed: see its setup log in the dashboard")
    edge = server_ids[0]

    async with c.db.sessionmaker() as session:
        priya = await _member(c, session, PEOPLE[0][0], org_id)
        say("creating projects, environments, variables and domains")
        shop = await projects.create(
            session,
            priya,
            ProjectCreate(
                org_id=org_id, name="Storefront", description="The Northwind shop front end"
            ),
        )
        await github.connect_repository(
            c, session, priya, shop.id, RepositoryConnect(full_name="northwind/storefront")
        )
        shop_staging = await projects.create_environment(
            session,
            priya,
            shop.id,
            EnvironmentCreate(
                name="staging",
                kind="staging",
                branch="main",
                server_id=edge,
                container_port=8080,
                health_path="/healthz",
                auto_deploy=True,
            ),
        )
        shop_prod = await projects.create_environment(
            session,
            priya,
            shop.id,
            EnvironmentCreate(
                name="production",
                kind="production",
                branch="main",
                server_id=edge,
                container_port=8080,
                health_path="/healthz",
            ),
        )
        status_page = await projects.create(
            session,
            priya,
            ProjectCreate(org_id=org_id, name="Status page", description="status.northwind.test"),
        )
        await github.connect_repository(
            c, session, priya, status_page.id, RepositoryConnect(full_name="northwind/status-page")
        )
        status_staging = await projects.create_environment(
            session,
            priya,
            status_page.id,
            EnvironmentCreate(
                name="staging",
                kind="staging",
                branch="main",
                server_id=edge,
                container_port=8080,
                health_path="/healthz",
                auto_deploy=True,
            ),
        )
        for env, values in (
            (
                shop_staging,
                [
                    ("APP_GREETING", "Welcome to Northwind (staging)", False),
                    ("PAYMENT_API_KEY", "pk_test_northwind_staging_4f9a2c71", True),
                    ("LOG_LEVEL", "debug", False),
                ],
            ),
            (
                shop_prod,
                [
                    ("APP_GREETING", "Welcome to Northwind", False),
                    ("PAYMENT_API_KEY", "pk_live_northwind_8d71e0b3c55a", True),
                    ("LOG_LEVEL", "info", False),
                ],
            ),
            (status_staging, [("STATUS_TOKEN", "st_northwind_status_91ab27", True)]),
        ):
            for key, value, secret in values:
                await variables.upsert(
                    c, session, priya, env, VariableIn(key=key, value=value, is_secret=secret)
                )
        await domains.attach(c, session, priya, shop_prod.id, "shop.northwind.test")
        shop_staging_id, shop_prod_id, status_staging_id = (
            shop_staging.id,
            shop_prod.id,
            status_staging.id,
        )

    async def deploy(email: str, env_id: uuid.UUID) -> uuid.UUID:
        async with c.db.sessionmaker() as session:
            m = await _member(c, session, email, org_id)
            d = await deployments.request(c, session, m, env_id, ref=None, build_id=None)
            return d.id

    async def push(full_name: str, env_id: uuid.UUID) -> uuid.UUID:
        started = time.time()
        async with httpx.AsyncClient(timeout=60) as http:
            resp = await http.post(
                f"{s.demo_mock_github_url}/_mock/advance", json={"full_name": full_name}
            )
            resp.raise_for_status()
            say(f"pushed to {full_name}: {resp.json()['message']}")
        return await latest_deployment(c, env_id, started - 1)

    async def production(build_id: uuid.UUID, *, confirm: bool) -> uuid.UUID | None:
        async with c.db.sessionmaker() as session:
            m = await _member(c, session, PEOPLE[0][0], org_id)
            conf, token = await confirmations.create(
                c,
                session,
                m,
                ConfirmationCreate(kind="deploy", environment_id=shop_prod_id, build_id=build_id),
            )
            say(f"prepared: {conf.summary}")
            if not confirm:
                return None
            done = await confirmations.begin(c, session, m, conf.id, token, conf.digest)
            say("confirmed by its author with the one-time token and digest")
            return done.deployment_id

    async def build_of(deployment_id: uuid.UUID) -> uuid.UUID:
        async with c.db.sessionmaker() as session:
            d = await session.get(Deployment, deployment_id)
            assert d is not None
            return d.build_id

    say("Storefront staging: first release")
    d1 = await deploy(PEOPLE[1][0], shop_staging_id)
    say(f"  -> {await wait_deployment(c, d1)}")
    d2 = await push("northwind/storefront", shop_staging_id)
    say(f"  -> {await wait_deployment(c, d2)}")
    say("Storefront production: release build of the staging release")
    prod = await production(await build_of(d2), confirm=True)
    assert prod is not None
    say(f"  -> {await wait_deployment(c, prod)}")
    d3 = await push("northwind/storefront", shop_staging_id)
    say(f"  -> {await wait_deployment(c, d3)} (the previous release keeps serving)")
    d4 = await push("northwind/storefront", shop_staging_id)
    say(f"  -> {await wait_deployment(c, d4)}")

    say("Status page staging")
    s1 = await deploy(PEOPLE[1][0], status_staging_id)
    say(f"  -> {await wait_deployment(c, s1)}")
    s2 = await push("northwind/status-page", status_staging_id)
    say(f"  -> {await wait_deployment(c, s2)} (build error)")
    s3 = await push("northwind/status-page", status_staging_id)
    say(f"  -> {await wait_deployment(c, s3)}")
    async with c.db.sessionmaker() as session:
        m = await _member(c, session, PEOPLE[1][0], org_id)
        rb = await deployments.rollback(c, session, m, s1)
        say("one-click rollback to the first release")
    say(f"  -> {await wait_deployment(c, rb.id)}")

    await production(await build_of(d4), confirm=False)
    say("left one production release awaiting its author's confirmation")
    async with c.db.sessionmaker() as session:
        builds = await session.scalar(select(Build.id).where(Build.org_id == org_id).limit(1))
        assert builds is not None
    _print_logins(s.demo_password)


def _print_logins(password: str) -> None:
    print("", flush=True)
    print("  Demo logins (password for all three):", password, flush=True)
    for email, name, role in PEOPLE:
        print(f"    {role:9} {name:15} {email}", flush=True)
