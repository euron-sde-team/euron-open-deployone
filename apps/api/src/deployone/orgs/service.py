"""Organizations (tenants) and their members.

Isolation is structural: every tenant row carries ``org_id`` and is reached only through a
``ScopedRepository`` (core/scope.py). Guards keep at least one admin in every organization.
"""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import Actor, record
from deployone.core.errors import AppError, ConflictError, NotFoundError
from deployone.core.security import hash_password, password_problems
from deployone.core.text import slugify
from deployone.orgs.access import Member
from deployone.orgs.models import Membership, Organization, User
from deployone.orgs.schemas import MemberAdd, OrgOut


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(func.lower(User.email) == email.lower()))


async def unique_slug(session: AsyncSession, base: str) -> str:
    slug, n = base, 2
    while await session.scalar(select(Organization.id).where(Organization.slug == slug)):
        slug = f"{base[:56]}-{n}"
        n += 1
    return slug


async def create_for(session: AsyncSession, user: User, name: str, actor: Actor) -> Organization:
    """A new organization administered by ``user`` (flushed, not committed)."""
    org = Organization(
        name=name.strip()[:120],
        slug=await unique_slug(session, slugify(name, "org")),
        created_by=user.id,
    )
    session.add(org)
    await session.flush()
    session.add(Membership(org_id=org.id, user_id=user.id, role="admin"))
    record(
        session,
        actor,
        "org.created",
        target_type="organization",
        target_id=org.id,
        org_id=org.id,
        name=org.name,
    )
    return org


async def _counts(
    session: AsyncSession, model: type[object], ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    column = model.org_id  # type: ignore[attr-defined]
    rows = await session.execute(
        select(column, func.count()).where(column.in_(ids)).group_by(column)
    )
    return {k: int(v) for k, v in rows.all()}


async def list_for(session: AsyncSession, user: User) -> list[OrgOut]:
    """The user's organizations with member, server and project counts (three grouped
    queries, whatever the number of organizations)."""
    from deployone.projects.models import Project
    from deployone.servers.models import Server

    if user.role == "admin":
        orgs = (await session.scalars(select(Organization).order_by(Organization.name))).all()
        rows = [(o, "admin") for o in orgs]
    else:
        result = await session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == user.id)
            .order_by(Organization.name)
        )
        rows = [(o, str(r)) for o, r in result.all()]
    ids = [o.id for o, _ in rows]
    members = await _counts(session, Membership, ids) if ids else {}
    servers = await _counts(session, Server, ids) if ids else {}
    projects = await _counts(session, Project, ids) if ids else {}
    return [
        OrgOut(
            id=o.id,
            name=o.name,
            slug=o.slug,
            role=role,
            members=members.get(o.id, 0),
            servers=servers.get(o.id, 0),
            projects=projects.get(o.id, 0),
            created_at=o.created_at,
        )
        for o, role in rows
    ]


async def get_out(session: AsyncSession, m: Member) -> OrgOut:
    for o in await list_for(session, m.user):
        if o.id == m.org_id:
            return o
    raise NotFoundError("Organization not found")


async def rename(session: AsyncSession, m: Member, name: str) -> None:
    org = await session.get(Organization, m.org_id)
    if org is None:
        raise NotFoundError("Organization not found")
    org.name = name.strip()
    record(
        session,
        m.actor,
        "org.updated",
        target_type="organization",
        target_id=org.id,
        org_id=org.id,
        name=org.name,
    )
    await session.commit()


async def members(session: AsyncSession, org_id: uuid.UUID) -> list[tuple[Membership, User]]:
    result = await session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.org_id == org_id)
        .order_by(User.name, User.id)
    )
    return [(m, u) for m, u in result.all()]


async def add_member(session: AsyncSession, m: Member, data: MemberAdd) -> tuple[Membership, User]:
    user = await user_by_email(session, data.email)
    if user is None:
        if not (data.name and data.password):
            raise NotFoundError(
                "No account has this email. Give a name and a temporary password to create one",
                code="user_not_found",
            )
        if problems := password_problems(data.password):
            raise AppError(
                "Password needs " + ", ".join(problems),
                code="weak_password",
                details={"problems": problems},
            )
        user = User(
            email=data.email.lower(),
            name=data.name.strip(),
            role="user",
            password_hash=await asyncio.to_thread(hash_password, data.password),
        )
        session.add(user)
        await session.flush()
        record(
            session,
            m.actor,
            "user.created",
            target_type="user",
            target_id=user.id,
            org_id=m.org_id,
            email=user.email,
        )
    elif await session.get(Membership, (m.org_id, user.id)):
        raise ConflictError("This person is already in the organization", code="already_member")
    membership = Membership(org_id=m.org_id, user_id=user.id, role=data.role)
    session.add(membership)
    record(
        session,
        m.actor,
        "org.member_added",
        target_type="user",
        target_id=user.id,
        org_id=m.org_id,
        email=user.email,
        role=data.role,
    )
    await session.commit()
    await session.refresh(membership)
    return membership, user


async def _admin_count(session: AsyncSession, org_id: uuid.UUID) -> int:
    rows = await session.scalars(
        select(Membership.user_id)
        .where(Membership.org_id == org_id, Membership.role == "admin")
        .with_for_update()
    )
    return len(rows.all())


async def update_member(
    session: AsyncSession, m: Member, user_id: uuid.UUID, role: str
) -> tuple[Membership, User]:
    membership = await session.get(Membership, (m.org_id, user_id))
    user = await session.get(User, user_id)
    if membership is None or user is None:
        raise NotFoundError("Member not found")
    if (
        membership.role == "admin"
        and role != "admin"
        and await _admin_count(session, m.org_id) <= 1
    ):
        raise ConflictError("An organization needs at least one admin", code="last_admin")
    membership.role = role
    record(
        session,
        m.actor,
        "org.member_updated",
        target_type="user",
        target_id=user_id,
        org_id=m.org_id,
        role=role,
    )
    await session.commit()
    return membership, user


async def remove_member(session: AsyncSession, m: Member, user_id: uuid.UUID) -> None:
    membership = await session.get(Membership, (m.org_id, user_id))
    if membership is None:
        raise NotFoundError("Member not found")
    if membership.role == "admin" and await _admin_count(session, m.org_id) <= 1:
        raise ConflictError("An organization needs at least one admin", code="last_admin")
    await session.delete(membership)
    record(
        session,
        m.actor,
        "org.member_removed",
        target_type="user",
        target_id=user_id,
        org_id=m.org_id,
    )
    await session.commit()
