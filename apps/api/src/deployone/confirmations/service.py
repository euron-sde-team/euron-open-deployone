"""The two-step confirmation every production release passes (acceptance criterion A3).

Adapted from DBPilot's confirmations service, step for step:

1. ``create``: an admin describes the release exactly (confirmations/payload.py: image,
   tag, registry digest, environment, target server, domains, configuration version) and
   it is stored with a one-time token (only its hash is kept), the digest of the payload
   and an expiry. A ``<kind>.requested`` audit entry records who asked for what. Nothing
   reaches a server; no deployment exists yet.
2. ``begin``: the same person sends the token and the digest back. The row is locked
   (a double submit runs once); it must be pending and unexpired; the token must match;
   the digest must equal the stored one; the person must still be an admin; and the
   release is described again from the current state, which must produce the same digest
   (nothing it covers changed since). Then, in one transaction, the status becomes
   ``executing``, a ``<kind>.confirmed`` audit entry is written, and the production
   deployment is created, bound to this confirmation. The worker refuses a production
   deployment whose confirmation is not ``executing`` (deployments/release.py).
3. ``finish``: the worker stores the real outcome (``executed`` or ``failed``).

There is no override. No setting, role, header or field skips a step: an instance
administrator confirms their own release like anyone else, a second admin cannot confirm
on someone's behalf, and every production path (deploy, rollback, webhook) lands here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import SYSTEM, Actor, record
from deployone.confirmations.models import Confirmation
from deployone.confirmations.payload import describe, digest_of, load_for
from deployone.confirmations.schemas import ConfirmationCreate, ConfirmationOut
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.errors import (
    ConflictError,
    GoneError,
    PermissionDeniedError,
    UnprocessableError,
)
from deployone.core.schemas import decode_cursor, encode_cursor
from deployone.core.scope import ScopedRepository
from deployone.core.security import constant_time_equals, new_confirmation_token, token_hash
from deployone.deployments import service as deployments
from deployone.orgs.access import Member
from deployone.projects.service import EnvironmentRepository


class ConfirmationRepository(ScopedRepository[Confirmation]):
    model = Confirmation
    noun = "Confirmation"


def to_out(c: Confirmation, viewer: uuid.UUID | None = None) -> ConfirmationOut:
    return ConfirmationOut(
        id=c.id,
        kind=c.kind,
        status=c.status,
        project_id=c.project_id,
        environment_id=c.environment_id,
        build_id=c.build_id,
        summary=c.summary,
        payload=c.payload or {},
        digest=c.digest,
        deployment_id=c.deployment_id,
        requested_by=c.requested_by,
        requested_by_label=c.requested_by_label,
        created_at=c.created_at,
        expires_at=c.expires_at,
        decided_at=c.decided_at,
        executed_at=c.executed_at,
        result=c.result,
        error=c.error,
        yours=viewer is not None and c.requested_by == viewer,
    )


async def create(
    container: Container, session: AsyncSession, m: Member, data: ConfirmationCreate
) -> tuple[Confirmation, str]:
    env = await EnvironmentRepository(session, m.scope).require(data.environment_id)
    if env.kind != "production":
        raise UnprocessableError(
            f"{env.name} is not a production environment; deploy to it directly",
            code="not_production",
        )
    m.require("admin", "Preparing a production release")
    if data.kind == "deploy":
        if data.build_id is None:
            raise UnprocessableError(
                "A production deploy names the build to release (build_id)", code="build_required"
            )
        build, rollback_of = await load_for(session, m.scope, data.build_id, None)
    else:
        if data.deployment_id is None:
            raise UnprocessableError(
                "A production rollback names the release to restore (deployment_id)",
                code="deployment_required",
            )
        target = await deployments.DeploymentRepository(session, m.scope).require(
            data.deployment_id
        )
        if target.environment_id != env.id:
            raise UnprocessableError(
                "That release belongs to another environment", code="not_a_previous_release"
            )
        await deployments.rollback_target(session, m.scope, target)
        build, rollback_of = await load_for(session, m.scope, target.build_id, target.id)
    payload, summary = await describe(
        session, m.scope, kind=data.kind, env=env, build=build, rollback_of=rollback_of
    )
    digest = digest_of(payload)
    token, hashed = new_confirmation_token()
    now = datetime.now(UTC)
    c = ConfirmationRepository(session, m.scope).add(
        Confirmation(
            id=uuid.uuid4(),
            project_id=env.project_id,
            environment_id=env.id,
            build_id=build.id,
            rollback_of_id=rollback_of.id if rollback_of else None,
            kind=data.kind,
            status="pending",
            requested_by=m.user_id,
            requested_by_label=m.actor.label,
            token_hash=hashed,
            digest=digest,
            summary=summary,
            payload=payload,
            expires_at=now + timedelta(seconds=container.settings.confirmation_ttl_s),
            created_at=now,
        )
    )
    record(
        session,
        m.actor,
        f"{data.kind}.requested",
        target_type="confirmation",
        target_id=c.id,
        org_id=m.org_id,
        project_id=env.project_id,
        environment=env.name,
        image=payload["image"],
        server=payload["server"],
        digest=digest,
    )
    await session.commit()
    metrics.CONFIRMATIONS.labels(data.kind, "requested").inc()
    return c, token


async def begin(
    container: Container,
    session: AsyncSession,
    m: Member,
    confirmation_id: uuid.UUID,
    token: str,
    digest: str,
) -> Confirmation:
    """Validate the second step and, in one transaction, mark it executing, write the
    ``*.confirmed`` audit entry and create the production deployment. Row-locked, so a
    double submit creates one deployment."""
    repo = ConfirmationRepository(session, m.scope)
    c = await repo.require(confirmation_id, lock=True)
    now = datetime.now(UTC)

    def reject(reason: str) -> None:
        record(
            session,
            m.actor,
            f"{c.kind}.confirmation_rejected",
            target_type="confirmation",
            target_id=c.id,
            org_id=m.org_id,
            project_id=c.project_id,
            reason=reason,
        )
        metrics.CONFIRMATIONS.labels(c.kind, "rejected").inc()

    if c.status != "pending":
        raise ConflictError(f"This confirmation is already {c.status}", code="confirmation_used")
    if c.expires_at < now:
        c.status = "expired"
        reject("expired")
        await session.commit()
        raise GoneError(
            "This confirmation expired. Prepare the release again", code="confirmation_expired"
        )
    if c.requested_by != m.user_id:
        reject("different_person")
        await session.commit()
        raise PermissionDeniedError(
            "Only the person who prepared this production release can confirm it",
            code="not_your_confirmation",
        )
    if not constant_time_equals(c.token_hash, token_hash(token)):
        reject("wrong_token")
        await session.commit()
        raise PermissionDeniedError("The confirmation token does not match", code="token_mismatch")
    if not constant_time_equals(c.digest, digest):
        reject("digest_mismatch")
        await session.commit()
        raise ConflictError(
            "What you confirmed is not what was prepared. Review the release again",
            code="digest_mismatch",
        )
    if not m.at_least("admin"):
        reject("not_admin")
        await session.commit()
        raise PermissionDeniedError(
            "You are no longer an admin of this organization", code="insufficient_role"
        )
    env = await EnvironmentRepository(session, m.scope).require(c.environment_id, lock=True)
    build, rollback_of = await load_for(session, m.scope, c.build_id, c.rollback_of_id)
    try:
        current, _ = await describe(
            session, m.scope, kind=c.kind, env=env, build=build, rollback_of=rollback_of
        )
        changed = digest_of(current) != c.digest
    except UnprocessableError:
        changed = True
    if changed:
        reject("release_changed")
        await session.commit()
        raise ConflictError(
            "The release changed since it was prepared (configuration, server, domains, or "
            "the live release). Prepare it again to see what would run now",
            code="release_changed",
        )
    c.status = "executing"
    c.decided_at = now
    record(
        session,
        m.actor,
        f"{c.kind}.confirmed",
        target_type="confirmation",
        target_id=c.id,
        org_id=m.org_id,
        project_id=c.project_id,
        digest=c.digest,
        image=(c.payload or {}).get("image"),
        server=(c.payload or {}).get("server"),
        environment=(c.payload or {}).get("environment"),
    )
    d = await deployments.new_deployment(
        session,
        m.scope,
        env,
        build.id,
        kind=c.kind,
        trigger="confirmation",
        actor=m.actor,
        confirmation_id=c.id,
        rollback_of_id=c.rollback_of_id,
    )
    c.deployment_id = d.id
    await session.commit()
    metrics.CONFIRMATIONS.labels(c.kind, "confirmed").inc()
    await queue.wake(container.redis, queue.WORKER)
    return c


async def finish(
    session: AsyncSession,
    c: Confirmation,
    *,
    ok: bool,
    result: dict[str, Any] | None,
    error: str | None,
) -> None:
    await session.execute(
        update(Confirmation)
        .where(Confirmation.id == c.id, Confirmation.status == "executing")
        .values(
            status="executed" if ok else "failed",
            executed_at=datetime.now(UTC),
            result=result,
            error=error,
        )
    )
    record(
        session,
        SYSTEM,
        f"{c.kind}.executed" if ok else f"{c.kind}.failed",
        target_type="confirmation",
        target_id=c.id,
        org_id=c.org_id,
        project_id=c.project_id,
        result=result,
        error=error,
    )
    await session.commit()
    metrics.CONFIRMATIONS.labels(c.kind, "executed" if ok else "failed").inc()


async def cancel(session: AsyncSession, m: Member, confirmation_id: uuid.UUID) -> Confirmation:
    c = await ConfirmationRepository(session, m.scope).require(confirmation_id, lock=True)
    if c.status != "pending":
        raise ConflictError(f"This confirmation is already {c.status}", code="confirmation_used")
    if c.requested_by != m.user_id and not m.at_least("admin"):
        raise PermissionDeniedError(
            "Only its author or an admin can cancel it", code="not_your_confirmation"
        )
    c.status = "cancelled"
    c.decided_at = datetime.now(UTC)
    record(
        session,
        m.actor,
        f"{c.kind}.cancelled",
        target_type="confirmation",
        target_id=c.id,
        org_id=m.org_id,
        project_id=c.project_id,
    )
    await session.commit()
    metrics.CONFIRMATIONS.labels(c.kind, "cancelled").inc()
    return c


async def list_page(
    session: AsyncSession, m: Member, *, status: str | None, cursor: str | None, limit: int
) -> tuple[list[Confirmation], str | None]:
    repo = ConfirmationRepository(session, m.scope)
    stmt = repo.select()
    if status:
        stmt = stmt.where(Confirmation.status == status)
    after = decode_cursor(cursor)
    if after:
        at, _, last = after.partition("|")
        try:
            at_dt, last_id = datetime.fromisoformat(at), uuid.UUID(last)
            stmt = stmt.where(
                (Confirmation.created_at < at_dt)
                | ((Confirmation.created_at == at_dt) & (Confirmation.id < last_id))
            )
        except ValueError:
            pass
    rows = list(
        (
            await session.scalars(
                stmt.order_by(Confirmation.created_at.desc(), Confirmation.id.desc()).limit(
                    limit + 1
                )
            )
        ).all()
    )
    nxt = None
    if len(rows) > limit:
        last_c = rows[limit - 1]
        nxt = encode_cursor(f"{last_c.created_at.isoformat()}|{last_c.id}")
    return rows[:limit], nxt


async def expire_stale(session: AsyncSession, actor: Actor = SYSTEM) -> int:
    """Mark pending confirmations past their expiry as expired (the worker's sweep)."""
    now = datetime.now(UTC)
    rows = (
        await session.scalars(
            select(Confirmation)
            .where(Confirmation.status == "pending", Confirmation.expires_at < now)
            .limit(500)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for c in rows:
        c.status = "expired"
        record(
            session,
            actor,
            f"{c.kind}.expired",
            target_type="confirmation",
            target_id=c.id,
            org_id=c.org_id,
            project_id=c.project_id,
        )
        metrics.CONFIRMATIONS.labels(c.kind, "expired").inc()
    await session.commit()
    return len(rows)
