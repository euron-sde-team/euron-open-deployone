"""Wake-ups over Redis lists, so waiting work starts immediately instead of on a poll.

Postgres is the queue (rows claimed with ``FOR UPDATE SKIP LOCKED`` or a guarded
``UPDATE``); Redis only carries the signal that a row is waiting. A lost signal (Redis
restarted, a wake-up nobody was blocked on) costs at most one poll interval, never a job:
every waiter also wakes on its timeout and looks at Postgres again.
"""

from __future__ import annotations

import asyncio
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from deployone.core import metrics

log = logging.getLogger("deployone.queue")

WORKER = "d1:wake:worker"


def agent_channel(server_id: object) -> str:
    return f"d1:wake:agent:{server_id}"


def job_done_channel(job_id: object) -> str:
    return f"d1:done:job:{job_id}"


async def wake(redis: Redis, channel: str, *, ttl_s: int = 300) -> None:
    """Signal one waiter. Bounded: the list never holds more than a handful of tokens."""
    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.lpush(channel, b"1")
            pipe.ltrim(channel, 0, 15)
            pipe.expire(channel, ttl_s)
            await pipe.execute()
    except (RedisError, OSError):
        metrics.DEPENDENCY_ERRORS.labels("redis", "wake").inc()
        log.warning("wake-up not sent", extra={"channel": channel})


async def wait(redis: Redis, channel: str, timeout_s: float) -> bool:
    """Block until woken or ``timeout_s`` passes. True when a signal arrived."""
    try:
        got = await redis.blpop([channel], timeout=max(timeout_s, 0.01))
    except (RedisError, OSError):
        metrics.DEPENDENCY_ERRORS.labels("redis", "wait").inc()
        # Redis is down: fall back to polling Postgres, without spinning.
        await asyncio.sleep(min(timeout_s, 1.0))
        return False
    return got is not None
