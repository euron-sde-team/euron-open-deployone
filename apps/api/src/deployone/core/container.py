"""Process-wide services, built once in the app lifespan and shared by every request.

Holding them in one object (on ``app.state``) instead of module globals keeps the app
factory re-entrant and lets tests build an isolated container per app.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx
from redis.asyncio import Redis

from deployone.core.aws import aws_client
from deployone.core.config import Settings
from deployone.core.db import Database
from deployone.core.kv import KV, RedisKV
from deployone.core.sealing import KeySealer, KmsSealer, LocalSealer
from deployone.core.storage import LocalStorage, ObjectStorage, S3Storage


def build_http_client(timeout_s: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_s, connect=5.0),
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
        follow_redirects=False,
        headers={"user-agent": "euron-open-deployone"},
    )


def build_redis(url: str) -> Redis:
    return Redis.from_url(
        url,
        decode_responses=False,
        socket_timeout=None,  # blocking reads (XREAD, BLPOP) set their own timeouts
        socket_connect_timeout=3.0,
        health_check_interval=15,
    )


def sealer_for(settings: Settings) -> KeySealer:
    """The sealer KEY_MODE selects: AWS KMS, or AES-256-GCM under LOCAL_MASTER_KEY."""
    if settings.key_mode == "kms":
        return KmsSealer(aws_client(settings, "kms"), settings.kms_key_id)
    return LocalSealer(settings.local_master_key)


@dataclass
class Container:
    settings: Settings
    db: Database
    kv: KV
    # Streams, wake-up lists and pub/sub (blocking reads), separate from the cache client.
    redis: Redis
    sealer: KeySealer
    storage: ObjectStorage
    # Outbound calls to GitHub.
    http: httpx.AsyncClient
    extras: dict[str, object] = field(default_factory=dict)

    @classmethod
    def build(cls, settings: Settings) -> Container:
        sealer = sealer_for(settings)
        storage: ObjectStorage = (
            S3Storage(aws_client(settings, "s3"), settings.objects_bucket)
            if settings.storage == "s3"
            else LocalStorage(settings.local_storage_dir)
        )
        return cls(
            settings=settings,
            db=Database(
                settings.database_url,
                pool_size=settings.db_pool_size,
                max_overflow=settings.db_max_overflow,
                pool_timeout_s=settings.db_pool_timeout_s,
            ),
            kv=RedisKV(settings.redis_url),
            redis=build_redis(settings.redis_url),
            sealer=sealer,
            storage=storage,
            http=build_http_client(settings.github_timeout_s),
        )

    async def close(self) -> None:
        await self.http.aclose()
        await self.kv.close()
        await self.redis.aclose()
        await self.db.dispose()
