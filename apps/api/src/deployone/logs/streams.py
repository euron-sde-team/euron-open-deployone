"""Live log streams (acceptance criterion A5), on Redis Streams.

Four kinds, each keyed by the id of what it describes:

* ``build:<build id>``: the clone and the real ``docker build`` / ``docker push`` output,
  written by the worker as it reads the build daemon's stream.
* ``release:<deployment id>``: each step of a release (pull, start, health check, route).
* ``runtime:<deployment id>``: the running container's stdout and stderr, shipped by the
  agent on the server and redacted at the gateway.
* ``setup:<server id>``: the SSH registration of a server.

Every line is redacted before it is appended. Streams are capped (``MAXLEN ~``) and
expire; build and setup logs are also archived to object storage when they finish, so
their history outlives Redis. The WebSocket endpoint (logs/router.py) replays a stream
from the start and then follows it with ``XREAD BLOCK``: what a viewer sees is the same
stream the producer writes, live, not a replay of a finished file.
"""

from __future__ import annotations

import gzip
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from redis.asyncio import Redis

from deployone.core import metrics
from deployone.core.storage import ObjectNotFoundError, ObjectStorage
from deployone.logs.redaction import Redactor

LogKind = Literal["build", "release", "runtime", "setup"]
MAX_LINE = 8_000


def key(kind: str, id_: object) -> str:
    return f"d1:logs:{kind}:{id_}"


def done_key(kind: str, id_: object) -> str:
    return f"d1:logs:{kind}:{id_}:done"


@dataclass(frozen=True)
class LogLine:
    id: str
    ts: datetime
    stream: str
    text: str


def _decode(entry_id: bytes | str, fields: dict[bytes, bytes]) -> LogLine:
    eid = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
    ts_ms = int(fields.get(b"t", b"0") or 0)
    return LogLine(
        id=eid,
        ts=datetime.fromtimestamp(ts_ms / 1000, UTC),
        stream=fields.get(b"s", b"stdout").decode(errors="replace"),
        text=fields.get(b"m", b"").decode(errors="replace"),
    )


async def append(
    redis: Redis,
    kind: LogKind,
    id_: object,
    lines: list[str],
    *,
    stream: str = "stdout",
    redactor: Redactor | None = None,
    maxlen: int = 20_000,
    ttl_s: int = 7 * 86_400,
    at: datetime | None = None,
) -> list[str]:
    """Append lines (redacted, capped in length) and return what was written."""
    if not lines:
        return []
    written: list[str] = []
    k = key(kind, id_)
    ts = int((at or datetime.now(UTC)).timestamp() * 1000)
    async with redis.pipeline(transaction=False) as pipe:
        for raw in lines:
            text = raw.rstrip("\r\n")[:MAX_LINE]
            if redactor is not None:
                text, n = redactor.redact(text)
                if n:
                    metrics.LOG_REDACTIONS.labels(kind).inc(n)
            written.append(text)
            pipe.xadd(k, {"t": str(ts), "s": stream, "m": text}, maxlen=maxlen, approximate=True)
        pipe.expire(k, ttl_s)
        await pipe.execute()
    metrics.LOG_LINES.labels(kind).inc(len(written))
    return written


async def mark_done(redis: Redis, kind: LogKind, id_: object, ttl_s: int = 7 * 86_400) -> None:
    await redis.set(done_key(kind, id_), b"1", ex=ttl_s)


async def is_done(redis: Redis, kind: LogKind, id_: object) -> bool:
    return bool(await redis.exists(done_key(kind, id_)))


async def history(redis: Redis, kind: LogKind, id_: object, limit: int = 5_000) -> list[LogLine]:
    entries = cast(
        list[tuple[bytes, dict[bytes, bytes]]], await redis.xrange(key(kind, id_), count=limit)
    )
    return [_decode(eid, fields) for eid, fields in entries]


async def follow(
    redis: Redis,
    kind: LogKind,
    id_: object,
    after: str,
    block_ms: int | None = 5_000,
    count: int = 500,
) -> list[LogLine]:
    """Lines after ``after`` (an entry id, ``0-0`` for the start), waiting up to
    ``block_ms`` for the first one (``None``: do not wait)."""
    got = cast(
        list[tuple[Any, list[tuple[bytes, dict[bytes, bytes]]]]] | None,
        await redis.xread({key(kind, id_): after}, count=count, block=block_ms),
    )
    out: list[LogLine] = []
    for _, entries in got or []:
        out.extend(_decode(eid, fields) for eid, fields in entries)
    return out


def archive_key(kind: LogKind, id_: object) -> str:
    return f"logs/{kind}/{id_}.log.gz"


async def archive(
    redis: Redis, storage: ObjectStorage, kind: LogKind, id_: object, limit: int = 1_000_000
) -> tuple[str, int]:
    """Write the whole stream, gzipped, to object storage; return its key and line count."""
    lines = await history(redis, kind, id_, limit=limit)
    body = "\n".join(
        f"{line.ts.isoformat()}\t{line.stream}\t{line.text}" for line in lines
    ).encode()
    k = archive_key(kind, id_)
    await storage.put(k, gzip.compress(body), "application/gzip")
    return k, len(lines)


async def read_archive(storage: ObjectStorage, log_key: str) -> list[LogLine]:
    try:
        raw = gzip.decompress(await storage.get(log_key)).decode(errors="replace")
    except ObjectNotFoundError:
        return []
    out: list[LogLine] = []
    for n, row in enumerate(raw.splitlines()):
        ts, _, rest = row.partition("\t")
        stream, _, text = rest.partition("\t")
        try:
            at = datetime.fromisoformat(ts)
        except ValueError:
            at = datetime.fromtimestamp(time.time(), UTC)
        out.append(LogLine(id=f"a-{n}", ts=at, stream=stream or "stdout", text=text))
    return out
