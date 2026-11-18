"""Exactly what a production release will run, as data, and its digest.

The payload names the immutable image (repository, tag, and the registry digest), the
commit it was built from, the environment, the target server (id, name and host), the
domains it will answer on, the release it replaces, and a version of the environment's
configuration (variable and secret *names*, plus a hash over row ids and update times,
never over values). The digest is SHA-256 over the canonical JSON of that payload.

``describe`` is called twice: when the confirmation is prepared, and again when it is
confirmed. If anything it covers changed in between (a secret re-set, the environment
moved to another server, a domain added, another release went live), the digests differ
and the confirmation is refused: a person confirms what will actually run, not what was
true a few minutes ago.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import orjson
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.builds.models import Build
from deployone.core.errors import UnprocessableError
from deployone.core.scope import OrgScope
from deployone.deployments.models import Deployment
from deployone.domains.models import Domain
from deployone.projects.models import Environment, Project
from deployone.servers.models import Server
from deployone.variables.models import EnvironmentVariable
from deployone.variables.service import config_version


def digest_of(payload: dict[str, Any]) -> str:
    return hashlib.sha256(orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)).hexdigest()


async def describe(
    session: AsyncSession,
    scope: OrgScope,
    *,
    kind: str,
    env: Environment,
    build: Build,
    rollback_of: Deployment | None,
) -> tuple[dict[str, Any], str]:
    if build.status != "succeeded" or not build.image_ref or not build.image_digest:
        raise UnprocessableError(
            "Only a successful build can be released", code="build_not_releasable"
        )
    if build.project_id != env.project_id:
        raise UnprocessableError(
            "That build belongs to another project", code="build_not_releasable"
        )
    project = await session.scalar(
        select(Project).where(Project.id == env.project_id, Project.org_id == scope.org_id)
    )
    server = await session.scalar(
        select(Server).where(Server.id == env.server_id, Server.org_id == scope.org_id)
    )
    assert project is not None and server is not None
    rows = list(
        (
            await session.scalars(
                select(EnvironmentVariable).where(
                    EnvironmentVariable.org_id == scope.org_id,
                    EnvironmentVariable.environment_id == env.id,
                )
            )
        ).all()
    )
    domains = sorted(
        (
            await session.scalars(
                select(Domain.hostname).where(
                    Domain.org_id == scope.org_id, Domain.environment_id == env.id
                )
            )
        ).all()
    )
    current = None
    if env.current_deployment_id:
        row = (
            await session.execute(
                select(Deployment, Build)
                .join(Build, Build.id == Deployment.build_id)
                .where(
                    Deployment.id == env.current_deployment_id, Deployment.org_id == scope.org_id
                )
            )
        ).first()
        if row is not None:
            d, b = row
            current = {
                "deployment_id": str(d.id),
                "number": d.number,
                "build_number": b.number,
                "image_digest": b.image_digest,
            }
    repository, _, tag = build.image_ref.rpartition(":")
    payload: dict[str, Any] = {
        "kind": kind,
        "project": {"id": str(project.id), "name": project.name},
        "environment": {"id": str(env.id), "name": env.name, "kind": env.kind},
        "server": {"id": str(server.id), "name": server.name, "host": server.host},
        "image": {"repository": repository, "tag": tag, "digest": build.image_digest},
        "build": {"id": str(build.id), "number": build.number},
        "commit": {
            "sha": build.commit_sha,
            "branch": build.branch,
            "message": build.commit_message[:300],
        },
        "release": {"container_port": env.container_port, "health_path": env.health_path},
        "domains": ([env.hostname] if env.hostname else []) + list(domains),
        "configuration": {
            "variables": sorted(v.key for v in rows if not v.is_secret),
            "secrets": sorted(v.key for v in rows if v.is_secret),
            "version": config_version(rows),
        },
        "replaces": current,
        "restores": {"deployment_id": str(rollback_of.id), "number": rollback_of.number}
        if rollback_of
        else None,
    }
    verb = "Roll back" if kind == "rollback" else "Deploy"
    summary = (
        f"{verb} {project.name} {env.name}: build #{build.number} "
        f"({(build.commit_sha or '')[:7]}) {tag}@{build.image_digest[:19]} on {server.name}"
    )
    return payload, summary


async def load_for(
    session: AsyncSession, scope: OrgScope, build_id: uuid.UUID, rollback_of_id: uuid.UUID | None
) -> tuple[Build, Deployment | None]:
    build = await session.scalar(
        select(Build).where(Build.id == build_id, Build.org_id == scope.org_id)
    )
    if build is None:
        raise UnprocessableError("That build does not exist", code="build_not_releasable")
    rollback_of = None
    if rollback_of_id:
        rollback_of = await session.scalar(
            select(Deployment).where(
                Deployment.id == rollback_of_id, Deployment.org_id == scope.org_id
            )
        )
    return build, rollback_of
