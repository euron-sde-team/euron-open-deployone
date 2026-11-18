"""Direct database helpers for tests that need a state the API only reaches through a
real build (a succeeded build row, a live deployment) without running one."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DIGEST = "sha256:" + "ab" * 32


async def sql(database: str, query: str, **params: Any) -> list[Any]:
    engine = create_async_engine(database)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(query), params)
            return list(result.fetchall()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def insert_build(
    database: str, org_id: str, project_id: str, number: int = 1, *, digest: str = DIGEST
) -> str:
    build_id = str(uuid.uuid4())
    await sql(
        database,
        "INSERT INTO builds (id, org_id, project_id, number, branch, commit_sha, commit_message, "
        "commit_author, status, image_ref, image_digest, log_lines, trigger, created_at, started_at, finished_at) "
        "VALUES (:id, :org, :project, :n, 'main', :sha, 'A tested change', 'Test', 'succeeded', "
        ":ref, :digest, 0, 'manual', :now, :now, :now)",
        id=build_id,
        org=org_id,
        project=project_id,
        n=number,
        sha=f"{number:040x}",
        ref=f"registry:5000/acme/shop:b{number}",
        digest=digest,
        now=datetime.now(UTC),
    )
    await sql(
        database,
        "UPDATE projects SET next_build_number = greatest(next_build_number, :n + 1) WHERE id = :p",
        n=number,
        p=project_id,
    )
    return build_id


async def mark_server_ready(database: str, server_id: str) -> None:
    await sql(
        database,
        "UPDATE servers SET status = 'ready', last_seen_at = now() WHERE id = :id",
        id=server_id,
    )
