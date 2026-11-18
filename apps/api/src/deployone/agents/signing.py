"""The installation's Ed25519 signing key, which signs every operation sent to an agent.

Created once, on first use, race-safe (``INSERT ... ON CONFLICT DO NOTHING`` then read
back), with the private half sealed through the configured KeySealer. The public half is
handed to every agent at enrollment and pinned in its credentials file: an agent refuses
any operation whose envelope does not verify against it, so a party that can reach the
agent's connection (or the gateway's database rows) still cannot make it run anything.

The envelope signs the exact bytes the agent will parse (``payload`` is base64 of the
JSON), so no canonical-JSON agreement between Python and Go is needed.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.core.container import Container
from deployone.system.models import SystemKey

KEY_NAME = "agent-signing"
_EXTRA = "agent_signer"


@dataclass(frozen=True)
class Signer:
    private: Ed25519PrivateKey
    public_b64: str

    def sign(self, payload: bytes) -> str:
        return base64.b64encode(self.private.sign(payload)).decode()

    def envelope(self, payload: bytes) -> dict[str, str]:
        return {
            "payload": base64.b64encode(payload).decode(),
            "signature": self.sign(payload),
            "key": self.public_b64,
        }


def _public_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode()


async def signer(container: Container, session: AsyncSession) -> Signer:
    cached = container.extras.get(_EXTRA)
    if isinstance(cached, Signer):
        return cached
    row = await session.scalar(select(SystemKey).where(SystemKey.name == KEY_NAME))
    if row is None:
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        sealed = await container.sealer.seal(
            base64.b64encode(raw).decode(), f"system_key:{KEY_NAME}"
        )
        await session.execute(
            insert(SystemKey)
            .values(name=KEY_NAME, private_sealed=sealed, public_key=_public_b64(key))
            .on_conflict_do_nothing(index_elements=[SystemKey.name])
        )
        await session.commit()
        row = await session.scalar(select(SystemKey).where(SystemKey.name == KEY_NAME))
        assert row is not None
    raw_b64 = await container.sealer.open(row.private_sealed, f"system_key:{KEY_NAME}")
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw_b64))
    result = Signer(private, row.public_key)
    container.extras[_EXTRA] = result
    return result
