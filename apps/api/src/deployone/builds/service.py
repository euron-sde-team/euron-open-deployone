"""Builds (acceptance criterion A2): clone, a real ``docker build``, push, all streamed.

``create`` stores a queued build. ``run`` (worker) claims it with a guarded
``UPDATE ... WHERE status = 'queued'``, so two workers never build the same row, clones
the commit into a throwaway workspace, builds it on the isolated build daemon, pushes it
to the registry, records the image digest, archives the log and deletes the workspace.
A failure at any step leaves no image behind that anything could release.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from deployone.audit.service import Actor, record
from deployone.builds import builder, git
from deployone.builds.models import Build
from deployone.core import metrics, queue
from deployone.core.container import Container
from deployone.core.errors import NotFoundError
from deployone.core.scope import OrgScope, ScopedRepository, locate_org
from deployone.github import service as github
from deployone.logs import streams
from deployone.logs.redaction import Redactor
from deployone.orgs.models import Organization
from deployone.projects.models import Project

log = logging.getLogger("deployone.builds")


class BuildRepository(ScopedRepository[Build]):
    model = Build
    noun = "Build"


async def next_number(
    session: AsyncSession, scope: OrgScope, project_id: uuid.UUID, column: str
) -> int:
    """Allocate the next per-project number atomically (one UPDATE ... RETURNING)."""
    col = getattr(Project, column)
    n = await session.scalar(
        update(Project)
        .where(Project.id == project_id, Project.org_id == scope.org_id)
        .values({column: col + 1})
        .returning(col - 1)
    )
    if n is None:
        raise NotFoundError("Project not found")
    return int(n)


async def create(
    session: AsyncSession,
    scope: OrgScope,
    project_id: uuid.UUID,
    *,
    branch: str,
    commit_sha: str | None,
    commit_message: str = "",
    commit_author: str = "",
    trigger: str,
    triggered_by: uuid.UUID | None,
    environment_id: uuid.UUID | None,
) -> Build:
    """A queued build (flushed, not committed)."""
    b = BuildRepository(session, scope).add(
        Build(
            id=uuid.uuid4(),
            project_id=project_id,
            environment_id=environment_id,
            number=await next_number(session, scope, project_id, "next_build_number"),
            branch=branch,
            commit_sha=commit_sha,
            commit_message=commit_message[:2000],
            commit_author=commit_author[:200],
            status="queued",
            trigger=trigger,
            triggered_by=triggered_by,
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return b


async def claim(session: AsyncSession, scope: OrgScope, build_id: uuid.UUID, worker: str) -> bool:
    result = await session.execute(
        update(Build)
        .where(Build.id == build_id, Build.org_id == scope.org_id, Build.status == "queued")
        .values(status="cloning", claimed_by=worker, started_at=datetime.now(UTC))
    )
    await session.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def _set(
    container: Container, scope: OrgScope, build_id: uuid.UUID, **values: object
) -> None:
    async with container.db.sessionmaker() as session:
        await session.execute(
            update(Build).where(Build.id == build_id, Build.org_id == scope.org_id).values(**values)
        )
        await session.commit()


async def wait_finished(
    container: Container, scope: OrgScope, build_id: uuid.UUID, timeout_s: float
) -> Build:
    """Wait for a build another worker is running (a promotion that raced its own build)."""
    deadline = time.monotonic() + timeout_s
    while True:
        async with container.db.sessionmaker() as session:
            b = await BuildRepository(session, scope).require(build_id)
            if b.status in ("succeeded", "failed") or time.monotonic() > deadline:
                return b
        await asyncio.sleep(1)


async def run(container: Container, build_id: uuid.UUID, worker: str) -> Build:
    """Claim and run one build. Returns the build as it ended (or as another worker has it)."""
    from deployone.variables.service import resolve

    settings = container.settings
    async with container.db.sessionmaker() as session:
        scope = OrgScope(await locate_org(session, Build, build_id))
        if not await claim(session, scope, build_id, worker):
            return await BuildRepository(session, scope).require(build_id)
        b = await BuildRepository(session, scope).require(build_id)
        project = await session.get(Project, b.project_id)
        org = await session.get(Organization, scope.org_id)
        repo = await github.RepositoryRepository(session, scope).for_project(b.project_id)
        token = await github.token_for(container, session, scope)
        build_args: dict[str, str] = {}
        if b.environment_id:
            build_args = (await resolve(container, session, scope, b.environment_id)).build_args
        number, branch, sha = b.number, b.branch, b.commit_sha
        trigger = b.trigger
    assert project is not None and org is not None
    secrets = {"github-token": token} if token else {}
    creds = builder.registry_credentials(settings)
    if creds:
        secrets["registry-password"] = creds.password
    redactor = Redactor(secrets)
    lines = 0

    async def emit(rows: list[str], stream: str = "stdout") -> None:
        nonlocal lines
        lines += len(rows)
        await streams.append(
            container.redis,
            "build",
            build_id,
            rows,
            stream=stream,
            redactor=redactor,
            maxlen=settings.log_stream_max_lines,
            ttl_s=settings.log_stream_ttl_s,
        )

    started = time.perf_counter()
    workspace = Path(settings.work_dir) / f"build-{build_id.hex}"
    status, error, digest, image_ref = "failed", None, None, None
    try:
        if repo is None:
            raise builder.BuildFailedError("The project has no repository connected", "clone")
        await emit(
            [f"==> Cloning {repo.full_name} ({branch}{' at ' + sha[:12] if sha else ''})"], "system"
        )
        try:
            commit, out = await git.clone(
                repo.clone_url,
                branch,
                workspace / "src",
                sha=sha,
                token=token,
                timeout_s=settings.clone_timeout_s,
            )
        except git.GitError as exc:
            await emit(exc.output.splitlines()[-40:], "stderr")
            raise builder.BuildFailedError(exc.message, "clone") from exc
        await emit(out[-20:])
        await emit([f"Commit {commit.sha[:12]} by {commit.author}: {commit.message}"], "system")
        await _set(
            container,
            scope,
            build_id,
            commit_sha=commit.sha,
            commit_message=commit.message[:2000],
            commit_author=commit.author[:200],
            status="building",
        )
        src = (workspace / "src").resolve()
        context_dir = (src / repo.build_context).resolve()
        dockerfile = (
            (context_dir / repo.dockerfile_path).resolve()
            if not repo.dockerfile_path.startswith("/")
            else None
        )
        if (
            not context_dir.is_relative_to(src)
            or dockerfile is None
            or not dockerfile.is_relative_to(src)
        ):
            raise builder.BuildFailedError(
                "The build context and Dockerfile must stay inside the repository", "build"
            )
        if not dockerfile.is_file():
            raise builder.BuildFailedError(
                f"No {repo.dockerfile_path} in {repo.build_context} at {commit.sha[:12]}. "
                "DeployOne 0.1.0 builds from a Dockerfile",
                "build",
            )
        repository = f"{settings.registry_host}/{org.slug}/{project.slug}"
        tag = f"b{number}"
        await emit(
            [f"==> docker build {repo.dockerfile_path} (context {repo.build_context})"], "system"
        )
        if build_args:
            await emit([f"Build arguments: {', '.join(sorted(build_args))}"], "system")
        digest = await builder.build_and_push(
            settings,
            context_dir=context_dir,
            dockerfile=str(dockerfile.relative_to(context_dir)),
            repository=repository,
            tag=tag,
            build_args=build_args,
            labels={
                "one.deployone.build": str(build_id),
                "one.deployone.commit": commit.sha,
                "org.opencontainers.image.revision": commit.sha,
            },
            on_lines=emit,
        )
        image_ref = f"{repository}:{tag}"
        await emit([f"==> Pushed {image_ref}@{digest}"], "system")
        status = "succeeded"
    except builder.BuildFailedError as exc:
        error = exc.message
        await emit([f"Build failed: {exc.message}"], "stderr")
    except Exception as exc:
        log.exception("build crashed", extra={"build_id": str(build_id)})
        error = f"Unexpected error during the build: {type(exc).__name__}"
        await emit([error], "stderr")
    finally:
        await asyncio.to_thread(shutil.rmtree, workspace, True)
    await streams.mark_done(container.redis, "build", build_id)
    log_key, _ = await streams.archive(container.redis, container.storage, "build", build_id)
    elapsed = time.perf_counter() - started
    async with container.db.sessionmaker() as session:
        b = await BuildRepository(session, scope).require(build_id)
        b.status = status
        b.error = error
        b.image_ref = image_ref
        b.image_digest = digest
        b.log_key = log_key
        b.log_lines = lines
        b.finished_at = datetime.now(UTC)
        record(
            session,
            Actor(None, f"system:{worker}", "system"),
            f"build.{status}",
            target_type="build",
            target_id=build_id,
            org_id=scope.org_id,
            project_id=b.project_id,
            number=number,
            commit=b.commit_sha,
            digest=digest,
            error=error,
            seconds=round(elapsed, 1),
        )
        await session.commit()
        await session.refresh(b)
    metrics.BUILDS.labels(trigger, status).inc()
    metrics.BUILD_SECONDS.labels(status).observe(elapsed)
    await queue.wake(container.redis, queue.WORKER)
    return b


def pull_ref(b: Build) -> str:
    """The immutable reference a server pulls: repository at the pushed digest."""
    assert b.image_ref and b.image_digest
    repository = b.image_ref.rsplit(":", 1)[0]
    return f"{repository}@{b.image_digest}"
