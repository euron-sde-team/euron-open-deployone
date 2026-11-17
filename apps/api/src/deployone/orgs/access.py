"""Who may do what in an organization (acceptance criterion A11).

Roles, lowest to highest:

* ``viewer``: sees the organization's servers, projects, builds, deployments, logs,
  domains and environment variable names (never secret values).
* ``deployer``: everything a viewer does, plus building, deploying and rolling back
  non-production environments, editing their variables and secrets, and attaching
  domains to them.
* ``admin``: everything, including registering servers, connecting GitHub, creating
  projects and environments, managing members, reading the audit log, and the only role
  that can prepare and confirm a production release.

Instance administrators (``users.role = 'admin'``) act as admins of every organization.
An organization the caller is not in answers 404, never 403, so its existence does not
leak.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import Actor
from deployone.auth.dependencies import CurrentUser, actor_of
from deployone.core.deps import ContainerDep, SessionDep
from deployone.core.errors import NotFoundError, PermissionDeniedError
from deployone.core.scope import OrgScope, locate_org
from deployone.orgs.models import Membership, User

ROLE_RANK = {"viewer": 0, "deployer": 1, "admin": 2}


@dataclass(frozen=True)
class Member:
    """The caller, resolved in one organization."""

    user: User
    org_id: uuid.UUID
    role: str
    actor: Actor

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def scope(self) -> OrgScope:
        return OrgScope(self.org_id)

    def at_least(self, role: str) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[role]

    def require(self, role: str, what: str) -> None:
        if not self.at_least(role):
            raise PermissionDeniedError(
                f"{what} needs the {role} role in this organization", code="insufficient_role"
            )


async def role_in(session: AsyncSession, user: User, org_id: uuid.UUID) -> str | None:
    """The user's role in the organization; instance admins are admins everywhere."""
    if user.role == "admin":
        return "admin"
    membership = await session.get(Membership, (org_id, user.id))
    return membership.role if membership else None


async def member_of(
    session: AsyncSession, user: User, actor: Actor, org_id: uuid.UUID, at_least: str = "viewer"
) -> Member:
    role = await role_in(session, user, org_id)
    if role is None:
        raise NotFoundError("Organization not found")
    member = Member(user, org_id, role, actor)
    if at_least != "viewer":
        member.require(at_least, "This")
    return member


@dataclass(frozen=True)
class Caller:
    """A signed-in person and their session, before an organization is known. Routes on a
    single resource resolve it with ``for_row``; list and create routes with ``in_org``."""

    user: User
    actor: Actor
    session: AsyncSession
    request: Request

    async def in_org(self, org_id: uuid.UUID, at_least: str = "viewer") -> Member:
        return await member_of(self.session, self.user, self.actor, org_id, at_least)

    async def for_row(self, model: type[Any], id_: uuid.UUID, at_least: str = "viewer") -> Member:
        try:
            org_id = await locate_org(self.session, model, id_)
            return await self.in_org(org_id, at_least)
        except NotFoundError:
            noun = getattr(model, "__noun__", "Item")
            raise NotFoundError(f"{noun} not found") from None


async def _caller(request: Request, user: CurrentUser, session: SessionDep) -> Caller:
    return Caller(user, actor_of(request), session, request)


CallerDep = Annotated[Caller, Depends(_caller)]
__all__ = ["ROLE_RANK", "CallerDep", "ContainerDep", "Member", "member_of", "role_in"]
