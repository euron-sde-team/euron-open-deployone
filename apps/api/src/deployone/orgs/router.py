from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from deployone.orgs import service
from deployone.orgs.access import CallerDep
from deployone.orgs.models import Membership, User
from deployone.orgs.schemas import MemberAdd, MemberOut, MemberUpdate, OrgCreate, OrgOut, OrgUpdate

router = APIRouter(prefix="/api/v1/orgs", tags=["orgs"])


def _member_out(membership: Membership, user: User) -> MemberOut:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        name=user.name,
        role=membership.role,  # type: ignore[arg-type]
        joined_at=membership.created_at,
        last_login_at=user.last_login_at,
    )


@router.get("", response_model=list[OrgOut], summary="Your organizations")
async def list_orgs(caller: CallerDep) -> list[OrgOut]:
    return await service.list_for(caller.session, caller.user)


@router.post("", response_model=OrgOut, status_code=201, summary="Create an organization")
async def create_org(body: OrgCreate, caller: CallerDep) -> OrgOut:
    org = await service.create_for(caller.session, caller.user, body.name, caller.actor)
    await caller.session.commit()
    return await service.get_out(caller.session, await caller.in_org(org.id))


@router.get("/{org_id}", response_model=OrgOut, summary="One organization")
async def get_org(org_id: uuid.UUID, caller: CallerDep) -> OrgOut:
    return await service.get_out(caller.session, await caller.in_org(org_id))


@router.patch("/{org_id}", response_model=OrgOut, summary="Rename an organization (admins)")
async def update_org(org_id: uuid.UUID, body: OrgUpdate, caller: CallerDep) -> OrgOut:
    m = await caller.in_org(org_id, "admin")
    await service.rename(caller.session, m, body.name)
    return await service.get_out(caller.session, m)


@router.get("/{org_id}/members", response_model=list[MemberOut], summary="Members and roles")
async def list_members(org_id: uuid.UUID, caller: CallerDep) -> list[MemberOut]:
    await caller.in_org(org_id)
    return [_member_out(m, u) for m, u in await service.members(caller.session, org_id)]


@router.post(
    "/{org_id}/members",
    response_model=MemberOut,
    status_code=201,
    summary="Add a person (admins; a new account needs a name and a temporary password)",
)
async def add_member(org_id: uuid.UUID, body: MemberAdd, caller: CallerDep) -> MemberOut:
    m = await caller.in_org(org_id, "admin")
    membership, user = await service.add_member(caller.session, m, body)
    return _member_out(membership, user)


@router.patch(
    "/{org_id}/members/{user_id}", response_model=MemberOut, summary="Change a role (admins)"
)
async def update_member(
    org_id: uuid.UUID, user_id: uuid.UUID, body: MemberUpdate, caller: CallerDep
) -> MemberOut:
    m = await caller.in_org(org_id, "admin")
    membership, user = await service.update_member(caller.session, m, user_id, body.role)
    return _member_out(membership, user)


@router.delete(
    "/{org_id}/members/{user_id}",
    status_code=204,
    summary="Remove a person from the organization (admins)",
)
async def remove_member(org_id: uuid.UUID, user_id: uuid.UUID, caller: CallerDep) -> Response:
    m = await caller.in_org(org_id, "admin")
    await service.remove_member(caller.session, m, user_id)
    return Response(status_code=204)
