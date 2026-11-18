"""Environment variables and secrets: sealed at rest, secrets never returned, every value
bound to its own row in the sealing context (a sealed value copied onto another row does
not open)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import record
from deployone.core.container import Container
from deployone.core.errors import NotFoundError, UnprocessableError
from deployone.core.scope import OrgScope, ScopedRepository
from deployone.logs.redaction import MIN_SECRET_LENGTH
from deployone.orgs.access import Member
from deployone.projects.models import Environment
from deployone.variables.models import EnvironmentVariable
from deployone.variables.schemas import VariableIn, VariableOut


class VariableRepository(ScopedRepository[EnvironmentVariable]):
    model = EnvironmentVariable
    noun = "Variable"

    async def for_environment(self, environment_id: uuid.UUID) -> list[EnvironmentVariable]:
        return await self.all(
            EnvironmentVariable.environment_id == environment_id,
            order_by=[EnvironmentVariable.key],
        )


def context(v: EnvironmentVariable) -> str:
    return f"env_var:{v.id}:{v.environment_id}:{v.key}"


def require_edit(m: Member, env: Environment) -> None:
    m.require("admin" if env.kind == "production" else "deployer", f"Changing {env.name} variables")


async def list_out(
    container: Container, session: AsyncSession, scope: OrgScope, env: Environment
) -> list[VariableOut]:
    out = []
    for v in await VariableRepository(session, scope).for_environment(env.id):
        value = None if v.is_secret else await container.sealer.open(v.value_sealed, context(v))
        out.append(
            VariableOut(
                key=v.key,
                value=value,
                is_secret=v.is_secret,
                build_time=v.build_time,
                updated_at=v.updated_at,
            )
        )
    return out


async def upsert(
    container: Container, session: AsyncSession, m: Member, env: Environment, data: VariableIn
) -> None:
    require_edit(m, env)
    if data.is_secret and len(data.value) < MIN_SECRET_LENGTH:
        raise UnprocessableError(
            f"Secrets need at least {MIN_SECRET_LENGTH} characters, so they can be redacted "
            "from logs reliably",
            code="secret_too_short",
        )
    repo = VariableRepository(session, m.scope)
    existing = await session.scalar(
        repo.select(
            EnvironmentVariable.environment_id == env.id, EnvironmentVariable.key == data.key
        )
    )
    v = existing or repo.add(
        EnvironmentVariable(id=uuid.uuid4(), environment_id=env.id, key=data.key)
    )
    v.is_secret = data.is_secret
    v.build_time = data.build_time and not data.is_secret
    v.value_sealed = await container.sealer.seal(data.value, context(v))
    v.updated_by = m.user_id
    record(
        session,
        m.actor,
        "variable.updated" if existing else "variable.created",
        target_type="environment",
        target_id=env.id,
        org_id=m.org_id,
        project_id=env.project_id,
        key=data.key,
        secret=data.is_secret,
    )
    await session.commit()


async def remove(session: AsyncSession, m: Member, env: Environment, key: str) -> None:
    require_edit(m, env)
    repo = VariableRepository(session, m.scope)
    v = await session.scalar(
        repo.select(EnvironmentVariable.environment_id == env.id, EnvironmentVariable.key == key)
    )
    if v is None:
        raise NotFoundError("Variable not found")
    await repo.delete(v)
    record(
        session,
        m.actor,
        "variable.deleted",
        target_type="environment",
        target_id=env.id,
        org_id=m.org_id,
        project_id=env.project_id,
        key=key,
    )
    await session.commit()


@dataclass(frozen=True)
class ResolvedConfig:
    plain: dict[str, str]
    secrets: dict[str, str]
    build_args: dict[str, str]
    version: str = ""

    @property
    def names(self) -> list[str]:
        return sorted(self.plain)

    @property
    def secret_names(self) -> list[str]:
        return sorted(self.secrets)


def config_version(rows: list[EnvironmentVariable]) -> str:
    """Changes whenever any variable is added, removed or re-set, without revealing (or
    hashing) a single value: only ids, keys and update times go in."""
    h = hashlib.sha256()
    for v in sorted(rows, key=lambda r: r.key):
        h.update(
            f"{v.id}|{v.key}|{v.is_secret}|{v.build_time}|{v.updated_at.isoformat()}\n".encode()
        )
    return h.hexdigest()


async def resolve(
    container: Container, session: AsyncSession, scope: OrgScope, environment_id: uuid.UUID
) -> ResolvedConfig:
    rows = await VariableRepository(session, scope).for_environment(environment_id)
    plain: dict[str, str] = {}
    secrets: dict[str, str] = {}
    build_args: dict[str, str] = {}
    for v in rows:
        value = await container.sealer.open(v.value_sealed, context(v))
        (secrets if v.is_secret else plain)[v.key] = value
        if v.build_time and not v.is_secret:
            build_args[v.key] = value
    return ResolvedConfig(plain, secrets, build_args, config_version(rows))


async def secret_values(
    container: Container, session: AsyncSession, scope: OrgScope, environment_id: uuid.UUID
) -> dict[str, str]:
    return (await resolve(container, session, scope, environment_id)).secrets


async def version_of(session: AsyncSession, scope: OrgScope, environment_id: uuid.UUID) -> str:
    return config_version(await VariableRepository(session, scope).for_environment(environment_id))
