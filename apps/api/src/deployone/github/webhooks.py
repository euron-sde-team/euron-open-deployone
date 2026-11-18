"""GitHub push webhooks: verified, deduplicated, and never a path to production.

A delivery is accepted only if its ``X-Hub-Signature-256`` is the HMAC-SHA256 of the raw
body under the secret DeployOne created for that repository (constant-time compare). The
same GitHub repository may be connected by several projects or organizations; each has its
own secret, and only the one whose secret verifies is acted on. Deliveries are
deduplicated by ``X-GitHub-Delivery`` (GitHub retries).

A push to a branch builds and deploys every environment of that project that tracks the
branch with auto-deploy on. Production environments cannot have auto-deploy (a CHECK
constraint), and this code refuses them again explicitly: a push never releases to
production (acceptance criterion A3).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

import orjson
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import WEBHOOK, record
from deployone.builds import service as builds
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.errors import AppError, AuthenticationError
from deployone.core.scope import OrgScope
from deployone.deployments import service as deployments
from deployone.github.models import Repository
from deployone.github.service import webhook_context
from deployone.projects.models import Environment

log = logging.getLogger("deployone.webhooks")


def signature(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def handle(
    container: Container,
    session: AsyncSession,
    *,
    event: str,
    delivery: str,
    signature_header: str,
    body: bytes,
) -> dict[str, Any]:
    try:
        payload = orjson.loads(body)
    except orjson.JSONDecodeError as exc:
        raise AppError("The body is not JSON", code="invalid_payload") from exc
    full_name = str(((payload.get("repository") or {}).get("full_name")) or "")
    candidates = (
        list(
            (
                await session.scalars(select(Repository).where(Repository.full_name == full_name))
            ).all()
        )
        if full_name
        else []
    )
    verified: list[Repository] = []
    for r in candidates:
        secret = await container.sealer.open(r.webhook_secret_sealed, webhook_context(r))
        if hmac.compare_digest(signature(secret, body), signature_header or ""):
            verified.append(r)
    if not verified:
        metrics.WEBHOOKS.labels(event, "bad_signature").inc()
        raise AuthenticationError("The webhook signature does not match", code="bad_signature")
    if delivery and not await container.redis.set(
        f"d1:webhook:{delivery}", b"1", nx=True, ex=86_400
    ):
        metrics.WEBHOOKS.labels(event, "duplicate").inc()
        return {"status": "duplicate"}
    if event == "ping":
        metrics.WEBHOOKS.labels(event, "ok").inc()
        return {"status": "pong"}
    if event != "push":
        metrics.WEBHOOKS.labels(event, "ignored").inc()
        return {"status": "ignored", "event": event}
    ref = str(payload.get("ref") or "")
    if not ref.startswith("refs/heads/") or payload.get("deleted"):
        metrics.WEBHOOKS.labels(event, "ignored").inc()
        return {"status": "ignored", "reason": "not a branch push"}
    branch = ref.removeprefix("refs/heads/")
    sha = str(payload.get("after") or "")
    head = payload.get("head_commit") or {}
    started: list[str] = []
    skipped_production: list[str] = []
    for r in verified:
        scope = OrgScope(r.org_id)
        envs = (
            await session.scalars(
                select(Environment).where(
                    Environment.org_id == r.org_id,
                    Environment.project_id == r.project_id,
                    Environment.branch == branch,
                )
            )
        ).all()
        for env in envs:
            if env.kind == "production":
                skipped_production.append(env.name)
                continue
            if not env.auto_deploy:
                continue
            b = await builds.create(
                session,
                scope,
                r.project_id,
                branch=branch,
                commit_sha=sha if len(sha) == 40 else None,
                commit_message=str(head.get("message") or "")[:2000],
                commit_author=str((head.get("author") or {}).get("name") or ""),
                trigger="webhook",
                triggered_by=None,
                environment_id=env.id,
            )
            d = await deployments.new_deployment(
                session, scope, env, b.id, kind="deploy", trigger="webhook", actor=WEBHOOK
            )
            record(
                session,
                WEBHOOK,
                "deployment.requested",
                target_type="deployment",
                target_id=d.id,
                org_id=r.org_id,
                project_id=r.project_id,
                environment=env.name,
                commit=sha,
                delivery=delivery,
            )
            started.append(str(d.id))
    await session.commit()
    if started:
        await queue.wake(container.redis, queue.WORKER)
    metrics.WEBHOOKS.labels(event, "ok").inc()
    return {
        "status": "accepted",
        "deployments": started,
        "production_not_deployed": skipped_production,
    }
