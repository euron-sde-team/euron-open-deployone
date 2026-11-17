"""Log endpoints: a WebSocket that replays then follows a stream live, and a plain GET for
history (from Redis while the stream lives, else from the archive)."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from typing import Literal

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.auth.dependencies import is_revoked
from deployone.builds.models import Build
from deployone.core.container import Container
from deployone.core.deps import ContainerDep
from deployone.core.errors import AppError
from deployone.core.middleware import SESSION_COOKIE
from deployone.core.schemas import ApiModel
from deployone.core.security import decode_session
from deployone.core.scope import locate_org
from deployone.deployments.models import Deployment
from deployone.logs import streams
from deployone.orgs.access import CallerDep, role_in
from deployone.orgs.models import User
from deployone.servers.models import Server

router = APIRouter(tags=["logs"])

DeploymentLogKind = Literal["build", "release", "runtime"]


class LogLineOut(ApiModel):
    id: str
    ts: str
    stream: str
    text: str


class LogPage(ApiModel):
    lines: list[LogLineOut]
    done: bool
    source: Literal["live", "archive"]


def _out(line: streams.LogLine) -> LogLineOut:
    return LogLineOut(id=line.id, ts=line.ts.isoformat(), stream=line.stream, text=line.text)


async def _target(session: AsyncSession, kind: str, model: type, id_: uuid.UUID) -> tuple[str, uuid.UUID, str | None]:
    """The stream (kind, id) a request names, and its archive key if any. Callers have
    already checked the caller may see ``id_``."""
    if model is Deployment and kind == "build":
        d = await session.get(Deployment, id_)
        assert d is not None
        b = await session.get(Build, d.build_id)
        assert b is not None
        return "build", b.id, b.log_key
    if model is Build:
        b = await session.get(Build, id_)
        assert b is not None
        return "build", b.id, b.log_key
    if model is Server:
        s = await session.get(Server, id_)
        assert s is not None
        return "setup", s.id, s.setup_log_key
    return kind, id_, None


async def _history(container: Container, kind: str, stream_id: uuid.UUID, archive_key: str | None) -> LogPage:
    lines = await streams.history(container.redis, kind, stream_id)  # type: ignore[arg-type]
    if lines:
        return LogPage(lines=[_out(x) for x in lines], done=await streams.is_done(container.redis, kind, stream_id), source="live")  # type: ignore[arg-type]
    if archive_key:
        return LogPage(lines=[_out(x) for x in await streams.read_archive(container.storage, archive_key)], done=True, source="archive")
    return LogPage(lines=[], done=False, source="live")


@router.get("/api/v1/deployments/{deployment_id}/logs/history", response_model=LogPage, summary="A deployment's build, release or runtime log so far")
async def deployment_history(
    deployment_id: uuid.UUID, caller: CallerDep, container: ContainerDep, kind: DeploymentLogKind = Query("release")
) -> LogPage:
    await caller.for_row(Deployment, deployment_id)
    k, sid, archive = await _target(caller.session, kind, Deployment, deployment_id)
    return await _history(container, k, sid, archive)


@router.get("/api/v1/servers/{server_id}/setup-log", response_model=LogPage, summary="The server's registration log")
async def setup_history(server_id: uuid.UUID, caller: CallerDep, container: ContainerDep) -> LogPage:
    await caller.for_row(Server, server_id)
    k, sid, archive = await _target(caller.session, "setup", Server, server_id)
    return await _history(container, k, sid, archive)


async def _ws_user(ws: WebSocket, container: Container) -> User | None:
    token = ws.cookies.get(SESSION_COOKIE) or ""
    auth = ws.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    claims = decode_session(token, container.settings.session_secret) if token else None
    if claims is None:
        return None
    async with container.db.sessionmaker() as session:
        user = await session.get(User, claims.user_id)
        if user is None or user.disabled or user.session_version != claims.session_version:
            return None
        if await is_revoked(session, claims):
            return None
        return user


async def _stream(ws: WebSocket, model: type, id_: uuid.UUID, kind: str) -> None:
    container: Container = ws.app.state.container
    origin = ws.headers.get("origin")
    allowed = set(container.settings.cors_origins) | {container.settings.public_url.rstrip("/")}
    if origin and origin.rstrip("/") not in allowed:
        await ws.close(code=4403)
        return
    user = await _ws_user(ws, container)
    if user is None:
        await ws.close(code=4401)
        return
    try:
        async with container.db.sessionmaker() as session:
            org_id = await locate_org(session, model, id_)
            if await role_in(session, user, org_id) is None:
                await ws.close(code=4404)
                return
            k, sid, archive = await _target(session, kind, model, id_)
    except AppError:
        await ws.close(code=4404)
        return
    await ws.accept()
    try:
        if archive and not await container.redis.exists(streams.key(k, sid)):
            for line in await streams.read_archive(container.storage, archive):
                await ws.send_json({"type": "line", **_out(line).model_dump()})
            await ws.send_json({"type": "done"})
            return
        after = "0-0"
        while True:
            lines = await streams.follow(container.redis, k, sid, after, block_ms=2_000)  # type: ignore[arg-type]
            for line in lines:
                await ws.send_json({"type": "line", **_out(line).model_dump()})
                after = line.id
            if not lines and k != "runtime" and await streams.is_done(container.redis, k, sid):  # type: ignore[arg-type]
                # Every line was appended before the done marker: drain what arrived
                # between the last read and the marker check, then close.
                while tail := await streams.follow(container.redis, k, sid, after, block_ms=None):  # type: ignore[arg-type]
                    for line in tail:
                        await ws.send_json({"type": "line", **_out(line).model_dump()})
                        after = line.id
                await ws.send_json({"type": "done"})
                return
            if not lines:
                await ws.send_json({"type": "ping"})
    except (WebSocketDisconnect, RedisError, asyncio.CancelledError, RuntimeError):
        pass
    finally:
        with contextlib.suppress(RuntimeError):
            await ws.close()


@router.websocket("/api/v1/deployments/{deployment_id}/logs")
async def deployment_logs(ws: WebSocket, deployment_id: uuid.UUID, kind: str = "release") -> None:
    """Live logs of one deployment: ``?kind=build|release|runtime``."""
    if kind not in ("build", "release", "runtime"):
        await ws.close(code=4422)
        return
    await _stream(ws, Deployment, deployment_id, kind)


@router.websocket("/api/v1/builds/{build_id}/logs")
async def build_logs(ws: WebSocket, build_id: uuid.UUID) -> None:
    await _stream(ws, Build, build_id, "build")


@router.websocket("/api/v1/servers/{server_id}/setup-log/live")
async def setup_logs(ws: WebSocket, server_id: uuid.UUID) -> None:
    await _stream(ws, Server, server_id, "setup")
