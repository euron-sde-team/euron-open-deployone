from __future__ import annotations

from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from deployone.core.db import Base, import_all_models

pytestmark = pytest.mark.integration


async def test_the_migrations_build_exactly_the_models(database: str) -> None:
    """The schema the migrations create is the schema the models describe: a column,
    index or constraint added to a model without a migration fails here."""
    import_all_models()

    def diff(conn: Connection) -> list[Any]:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        return list(compare_metadata(ctx, Base.metadata))

    engine = create_async_engine(database)
    try:
        async with engine.connect() as conn:
            changes = await conn.run_sync(diff)
    finally:
        await engine.dispose()
    assert changes == []
