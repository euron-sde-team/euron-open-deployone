"""Custom domains and their certificates (acceptance criterion A4).

Attaching a domain stores it ``pending``. The worker's domain pass (``sweep``) routes it
through the server's proxy as soon as the environment has a live release (``issuing``),
then asks the agent to probe the TLS endpoint until the proxy serves a certificate that is
not its built-in default: issued by the ACME CA, the domain is ``active`` with the issuer,
serial and expiry recorded. Active domains are probed again every
``DOMAIN_CHECK_INTERVAL_S``; a new serial is a renewal the proxy did by itself, and is
audited as ``domain.certificate_renewed``.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.agents import service as agents
from deployone.agents.proxy import proxy_settings
from deployone.audit.service import SYSTEM, record
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.errors import ConflictError, UnprocessableError
from deployone.core.locks import advisory_lock, route_lock_name
from deployone.core.scope import OrgScope, ScopedRepository
from deployone.deployments.models import Deployment
from deployone.domains.models import Domain
from deployone.domains.schemas import DomainOut
from deployone.orgs.access import Member
from deployone.projects.models import Environment
from deployone.projects.service import EnvironmentRepository, route_id

log = logging.getLogger("deployone.domains")
HOSTNAME = re.compile(
    r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
DEFAULT_CERT = "TRAEFIK DEFAULT CERT"


class DomainRepository(ScopedRepository[Domain]):
    model = Domain
    noun = "Domain"


def to_out(d: Domain, env: Environment | None) -> DomainOut:
    return DomainOut(
        id=d.id,
        project_id=d.project_id,
        environment_id=d.environment_id,
        environment_name=env.name if env else "",
        hostname=d.hostname,
        url=f"https://{d.hostname}",
        status=d.status,
        status_detail=d.status_detail,
        cert_issuer=d.cert_issuer,
        cert_subject=d.cert_subject,
        cert_serial=d.cert_serial,
        cert_not_before=d.cert_not_before,
        cert_not_after=d.cert_not_after,
        cert_checked_at=d.cert_checked_at,
        cert_renewals=d.cert_renewals,
        created_at=d.created_at,
    )


def require_edit(m: Member, env: Environment) -> None:
    m.require("admin" if env.kind == "production" else "deployer", f"Changing {env.name} domains")


async def list_out(
    session: AsyncSession, m: Member, project_id: uuid.UUID | None
) -> list[DomainOut]:
    repo = DomainRepository(session, m.scope)
    where = [Domain.project_id == project_id] if project_id else []
    rows = await repo.all(*where, order_by=[Domain.hostname])
    envs = (
        {
            e.id: e
            for e in await EnvironmentRepository(session, m.scope).all(
                Environment.id.in_({d.environment_id for d in rows})
            )
        }
        if rows
        else {}
    )
    return [to_out(d, envs.get(d.environment_id)) for d in rows]


async def attach(
    container: Container, session: AsyncSession, m: Member, environment_id: uuid.UUID, hostname: str
) -> Domain:
    env = await EnvironmentRepository(session, m.scope).require(environment_id)
    require_edit(m, env)
    host = hostname.strip().lower().rstrip(".")
    if not HOSTNAME.match(host):
        raise UnprocessableError(
            "Enter a hostname such as shop.example.com", code="invalid_hostname"
        )
    if host == env.hostname:
        raise ConflictError("That is the environment's own generated hostname", code="domain_taken")
    # Global uniqueness: DNS can point a name at one server only. The answer does not say
    # which organization holds it.
    if await session.scalar(select(Domain.id).where(Domain.hostname == host)):
        raise ConflictError(
            "This hostname is already attached in this DeployOne", code="domain_taken"
        )
    d = DomainRepository(session, m.scope).add(
        Domain(
            id=uuid.uuid4(),
            project_id=env.project_id,
            environment_id=env.id,
            hostname=host,
            status="pending",
            status_detail="Point its DNS A record at the server; it attaches with the live release",
            created_by=m.user_id,
        )
    )
    record(
        session,
        m.actor,
        "domain.attached",
        target_type="domain",
        target_id=d.id,
        org_id=m.org_id,
        project_id=env.project_id,
        hostname=host,
        environment=env.name,
    )
    await session.commit()
    await queue.wake(container.redis, queue.WORKER)
    return d


async def _hosts(session: AsyncSession, scope: OrgScope, env: Environment) -> list[str]:
    names = (
        await session.scalars(
            select(Domain.hostname)
            .where(Domain.org_id == scope.org_id, Domain.environment_id == env.id)
            .order_by(Domain.hostname)
        )
    ).all()
    return ([env.hostname] if env.hostname else []) + list(names)


async def _live_port(session: AsyncSession, scope: OrgScope, env: Environment) -> int | None:
    if not env.current_deployment_id:
        return None
    d = await session.scalar(
        select(Deployment).where(
            Deployment.id == env.current_deployment_id, Deployment.org_id == scope.org_id
        )
    )
    return d.host_port if d and d.status == "live" else None


async def detach(
    container: Container, session: AsyncSession, m: Member, domain_id: uuid.UUID
) -> None:
    repo = DomainRepository(session, m.scope)
    d = await repo.require(domain_id)
    env = await EnvironmentRepository(session, m.scope).require(d.environment_id)
    require_edit(m, env)
    record(
        session,
        m.actor,
        "domain.detached",
        target_type="domain",
        target_id=d.id,
        org_id=m.org_id,
        project_id=d.project_id,
        hostname=d.hostname,
    )
    await repo.delete(d)
    await session.commit()
    await reroute(container, m.scope, env.id)


async def reroute(container: Container, scope: OrgScope, environment_id: uuid.UUID) -> bool:
    """Write the environment's route from what is live now and every hostname it has (under
    the environment's route lock). False when nothing is live yet."""
    async with advisory_lock(container.db, route_lock_name(environment_id)):
        async with container.db.sessionmaker() as session:
            env = await EnvironmentRepository(session, scope).require(environment_id)
            port = await _live_port(session, scope, env)
            hosts = await _hosts(session, scope, env)
            server_id = env.server_id
        if port is None:
            return False
        if hosts:
            params = {
                "route_id": route_id(environment_id),
                "hosts": hosts,
                "upstream_port": port,
                "tls": True,
                "proxy": proxy_settings(container.settings),
            }
            result = await agents.run(
                container, scope, server_id, "proxy.route", params, timeout_s=120
            )
        else:
            result = await agents.run(
                container,
                scope,
                server_id,
                "proxy.unroute",
                {"route_id": route_id(environment_id)},
                timeout_s=60,
            )
        result.require()
        return True


def _parse_time(value: object) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


async def probe(
    container: Container, scope: OrgScope, d: Domain, server_id: uuid.UUID
) -> dict[str, object] | None:
    result = await agents.run(
        container, scope, server_id, "tls.probe", {"host": d.hostname}, timeout_s=30
    )
    if not result.ok:
        metrics.CERTIFICATE_CHECKS.labels("probe_failed").inc()
        return None
    return result.result


async def sweep(container: Container) -> int:
    """One pass over domains that need work (worker). Returns how many were touched."""
    settings = container.settings
    now = datetime.now(UTC)
    recheck = now - timedelta(seconds=settings.domain_check_interval_s)
    async with container.db.sessionmaker() as session:
        rows = (
            await session.execute(
                select(Domain, Environment)
                .join(Environment, Environment.id == Domain.environment_id)
                .where(
                    or_(
                        Domain.status.in_(("pending", "issuing")),
                        (Domain.status == "active")
                        & ((Domain.cert_checked_at.is_(None)) | (Domain.cert_checked_at < recheck)),
                    ),
                    Environment.current_deployment_id.is_not(None),
                )
                .order_by(Domain.updated_at)
                .limit(10)
            )
        ).all()
    touched = 0
    for d, env in rows:
        scope = OrgScope(d.org_id)
        try:
            await _step(container, scope, d.id, env)
            touched += 1
        except agents.AgentOpError as exc:
            log.warning("domain step failed", extra={"domain": d.hostname, "error": exc.message})
    return touched


async def _step(
    container: Container, scope: OrgScope, domain_id: uuid.UUID, env: Environment
) -> None:
    settings = container.settings
    async with container.db.sessionmaker() as session:
        d = await DomainRepository(session, scope).require(domain_id)
        if d.status == "pending":
            await session.commit()
            try:
                routed = await reroute(container, scope, env.id)
            except agents.AgentOpError as exc:
                d = await DomainRepository(session, scope).require(domain_id)
                d.status, d.status_detail = "failed", exc.message[:2000]
                await session.commit()
                return
            if not routed:
                return
            d = await DomainRepository(session, scope).require(domain_id)
            d.status, d.status_detail = "issuing", "Routed; waiting for the ACME certificate"
            d.issuing_since = datetime.now(UTC)
            await session.commit()
            return
        info = await probe(container, scope, d, env.server_id)
        d = await DomainRepository(session, scope).require(domain_id)
        now = datetime.now(UTC)
        d.cert_checked_at = now
        if (
            not info
            or not info.get("issuer")
            or DEFAULT_CERT in str(info.get("subject", ""))
            or DEFAULT_CERT in str(info.get("issuer", ""))
        ):
            since = d.issuing_since or d.updated_at
            if d.status == "issuing" and now - since > timedelta(
                seconds=settings.certificate_wait_s
            ):
                d.status = "failed"
                d.status_detail = (
                    "No certificate was issued. Check that the domain's DNS points "
                    "at the server and port 80 is reachable"
                )
                metrics.CERTIFICATE_CHECKS.labels("not_issued").inc()
            await session.commit()
            return
        serial = str(info.get("serial") or "")
        renewed = d.status == "active" and d.cert_serial and serial and serial != d.cert_serial
        d.cert_issuer = str(info.get("issuer"))[:400]
        d.cert_subject = str(info.get("subject") or "")[:400]
        d.cert_not_before = _parse_time(info.get("not_before"))
        d.cert_not_after = _parse_time(info.get("not_after"))
        if renewed:
            d.cert_renewals += 1
            record(
                session,
                SYSTEM,
                "domain.certificate_renewed",
                target_type="domain",
                target_id=d.id,
                org_id=scope.org_id,
                project_id=d.project_id,
                hostname=d.hostname,
                previous_serial=d.cert_serial,
                serial=serial,
            )
        elif d.status != "active":
            record(
                session,
                SYSTEM,
                "domain.certificate_issued",
                target_type="domain",
                target_id=d.id,
                org_id=scope.org_id,
                project_id=d.project_id,
                hostname=d.hostname,
                issuer=d.cert_issuer,
                serial=serial,
            )
        d.cert_serial = serial[:80]
        d.status, d.status_detail = "active", "Certificate issued and served by the proxy"
        await session.commit()
        metrics.CERTIFICATE_CHECKS.labels("renewed" if renewed else "ok").inc()
