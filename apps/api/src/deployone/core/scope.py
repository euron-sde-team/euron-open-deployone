"""Tenant isolation, made structural (acceptance criterion A10).

Every tenant table carries an ``org_id`` column, and every repository is a
``ScopedRepository`` built for one ``OrgScope``. Its ``select()`` always carries
``org_id = <scope>``, ``get()`` is a scoped select (never ``session.get``, which ignores
tenancy), and ``add()`` refuses a row stamped with another organization. A route can
therefore not read or write another organization's rows by forgetting a filter: the only
way to a row is through a repository, and the repository has no unscoped door.

The one deliberate exception is ``locate_org``: a flat route such as
``/api/v1/servers/{id}`` first learns which organization the id belongs to (only that, one
column), then the caller's membership in that organization is checked, then the row is
loaded through the scoped repository. Ids of organizations the caller is not in answer 404.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.core.errors import NotFoundError


@dataclass(frozen=True, slots=True)
class OrgScope:
    org_id: uuid.UUID


class CrossTenantWriteError(RuntimeError):
    """A row stamped with another organization was handed to a scoped repository."""


class ScopedRepository[M]:
    """Data access for one tenant table, always filtered to one organization."""

    model: ClassVar[type[Any]]
    noun: ClassVar[str] = "Item"

    def __init__(self, session: AsyncSession, scope: OrgScope) -> None:
        self.session = session
        self.scope = scope

    def select(self, *where: Any) -> Select[M]:
        stmt: Select[M] = select(self.model).where(self.model.org_id == self.scope.org_id)
        return stmt.where(*where) if where else stmt

    def count_stmt(self, *where: Any) -> Select[int]:
        return (
            select(func.count())
            .select_from(self.model)
            .where(self.model.org_id == self.scope.org_id, *where)
        )

    async def get(self, id_: uuid.UUID, *, lock: bool = False) -> M | None:
        stmt = self.select(self.model.id == id_)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        row: M | None = await self.session.scalar(stmt)
        return row

    async def require(self, id_: uuid.UUID, *, lock: bool = False) -> M:
        row = await self.get(id_, lock=lock)
        if row is None:
            raise NotFoundError(f"{self.noun} not found")
        return row

    async def all(self, *where: Any, order_by: Sequence[Any] = ()) -> list[M]:
        stmt = self.select(*where)
        if order_by:
            stmt = stmt.order_by(*order_by)
        return list((await self.session.scalars(stmt)).all())

    async def count(self, *where: Any) -> int:
        return int(await self.session.scalar(self.count_stmt(*where)) or 0)

    def add(self, row: M) -> M:
        org_id = getattr(row, "org_id", None)
        if org_id is None:
            row.org_id = self.scope.org_id  # type: ignore[attr-defined]
        elif org_id != self.scope.org_id:
            raise CrossTenantWriteError(f"{self.noun} belongs to another organization")
        self.session.add(row)
        return row

    async def delete(self, row: M) -> None:
        if getattr(row, "org_id", None) != self.scope.org_id:
            raise CrossTenantWriteError(f"{self.noun} belongs to another organization")
        await self.session.delete(row)


async def locate_org(session: AsyncSession, model: type[Any], id_: uuid.UUID) -> uuid.UUID:
    """Which organization a row belongs to: the single unscoped read, one column only."""
    org_id = await session.scalar(select(model.org_id).where(model.id == id_))
    if org_id is None:
        raise NotFoundError(f"{getattr(model, '__noun__', 'Item')} not found")
    return uuid.UUID(str(org_id))
