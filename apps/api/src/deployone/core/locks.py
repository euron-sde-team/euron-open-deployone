"""Cross-process locks on Postgres advisory locks.

Used where two processes would otherwise race on something outside the database: the
proxy route of an environment, written by a release (deployments/release.py) and by a
domain change (domains/service.py). Whoever holds the lock reads the environment's live
release and writes the route from it, so the route always points at what is live now,
never at what was live when someone started.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text

from deployone.core.db import Database


def lock_key(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big", signed=True)


@asynccontextmanager
async def advisory_lock(db: Database, name: str, timeout_s: int = 300) -> AsyncIterator[None]:
    """Hold ``name`` for the block (waiting up to ``timeout_s``), on a connection of its own."""
    key = lock_key(name)
    async with db.engine.connect() as conn:
        await conn.execute(text(f"SET lock_timeout = '{int(timeout_s)}s'"))
        await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": key})
        await conn.commit()
        try:
            yield
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
            await conn.commit()


def route_lock_name(environment_id: object) -> str:
    return f"route:{environment_id}"
