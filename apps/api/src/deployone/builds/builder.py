"""The isolated build daemon: a real ``docker build`` and ``docker push`` over the Docker
Engine API, with output streamed line by line as the daemon produces it.

The daemon is never the control plane's own Docker (no socket is mounted anywhere in the
control plane): it is a separate Engine reached over TCP with mutual TLS
(``BUILDER_DOCKER_HOST``, ``BUILDER_CERT_DIR``). A Dockerfile can therefore not reach the
control plane's containers, network or secrets.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import docker
from docker.tls import TLSConfig

from deployone.core.aws import aws_client
from deployone.core.config import Settings


class BuildFailedError(Exception):
    def __init__(self, message: str, stage: str) -> None:
        super().__init__(message)
        self.message = message
        self.stage = stage


@dataclass(frozen=True)
class RegistryCredentials:
    username: str
    password: str
    server: str

    def auth_config(self) -> dict[str, str]:
        return {"username": self.username, "password": self.password, "serveraddress": self.server}


def registry_credentials(settings: Settings) -> RegistryCredentials | None:
    """Push and pull credentials: none (a private network registry), basic, or a fresh ECR
    authorization token (valid 12 hours, fetched per build)."""
    if settings.registry_auth == "basic":
        return RegistryCredentials(
            settings.registry_username, settings.registry_password, settings.registry_host
        )
    if settings.registry_auth == "ecr":
        data = aws_client(settings, "ecr").get_authorization_token()["authorizationData"][0]
        user, _, password = base64.b64decode(data["authorizationToken"]).decode().partition(":")
        return RegistryCredentials(user, password, settings.registry_host)
    return None


def ensure_repository(settings: Settings, repository: str) -> None:
    """ECR needs a repository before the first push (a plain registry creates it on push).
    Created with scan on push and immutable tags (build tags ``b<n>`` are never reused)."""
    if settings.registry_auth != "ecr":
        return
    name = repository.split("/", 1)[1]
    ecr = aws_client(settings, "ecr")
    try:
        ecr.create_repository(
            repositoryName=name,
            imageTagMutability="IMMUTABLE",
            imageScanningConfiguration={"scanOnPush": True},
        )
    except ecr.exceptions.RepositoryAlreadyExistsException:
        return


def cert_dir(settings: Settings) -> Path:
    """The directory holding the build daemon's client TLS. PEMs passed through the
    environment (ECS secrets) are written there first, owner-readable only."""
    d = Path(settings.builder_cert_dir)
    pems = {
        "ca.pem": settings.builder_ca_pem,
        "cert.pem": settings.builder_cert_pem,
        "key.pem": settings.builder_key_pem,
    }
    if all(pems.values()):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name, pem in pems.items():
            f = d / name
            if not f.exists() or f.read_text() != pem:
                f.write_text(pem)
                f.chmod(0o600)
    return d


def client(settings: Settings, timeout_s: int) -> docker.DockerClient:
    tls: TLSConfig | bool = False
    if settings.builder_tls:
        d = cert_dir(settings)
        tls = TLSConfig(
            client_cert=(str(d / "cert.pem"), str(d / "key.pem")),
            ca_cert=str(d / "ca.pem"),
            verify=True,
        )
    return docker.DockerClient(base_url=settings.builder_docker_host, tls=tls, timeout=timeout_s)


async def stream_in_thread(
    produce: Callable[[], Iterator[dict[str, Any]]],
) -> AsyncIterator[dict[str, Any]]:
    """Run a blocking docker-py generator on a thread and yield its chunks as they arrive."""
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=2_000)

    def pump() -> None:
        try:
            for chunk in produce():
                asyncio.run_coroutine_threadsafe(q.put(("chunk", chunk)), loop).result()
        except BaseException as exc:
            asyncio.run_coroutine_threadsafe(q.put(("error", exc)), loop).result()
        else:
            asyncio.run_coroutine_threadsafe(q.put(("end", None)), loop).result()

    threading.Thread(target=pump, daemon=True, name="docker-stream").start()
    while True:
        kind, value = await q.get()
        if kind == "chunk":
            yield value
        elif kind == "error":
            raise value
        else:
            return


def _lines(text: str) -> list[str]:
    return [line for line in text.replace("\r", "\n").split("\n") if line.strip()]


async def build_and_push(
    settings: Settings,
    *,
    context_dir: Path,
    dockerfile: str,
    repository: str,
    tag: str,
    build_args: dict[str, str],
    labels: dict[str, str],
    on_lines: Callable[[list[str], str], Any],
) -> str:
    """Build ``repository:tag`` from ``context_dir`` and push it. Returns the pushed
    manifest digest (``sha256:...``). ``on_lines(lines, stream)`` receives output live."""
    api = client(settings, settings.build_timeout_s).api
    await asyncio.to_thread(ensure_repository, settings, repository)
    creds = await asyncio.to_thread(registry_credentials, settings)
    try:

        def build() -> Iterator[dict[str, Any]]:
            return api.build(
                path=str(context_dir),
                dockerfile=dockerfile,
                tag=f"{repository}:{tag}",
                buildargs=build_args or None,
                labels=labels,
                rm=True,
                forcerm=True,
                pull=False,
                decode=True,
            )

        image_id = None
        async with asyncio.timeout(settings.build_timeout_s):
            async for chunk in stream_in_thread(build):
                if "stream" in chunk:
                    await on_lines(_lines(str(chunk["stream"])), "stdout")
                if "status" in chunk:
                    await on_lines(
                        [f"{chunk.get('status')} {chunk.get('progress', '') or ''}".strip()],
                        "stdout",
                    )
                if "error" in chunk:
                    detail = str(chunk.get("error") or "")
                    await on_lines(_lines(detail), "stderr")
                    raise BuildFailedError(f"docker build failed: {detail.strip()[:500]}", "build")
                aux = chunk.get("aux") or {}
                if isinstance(aux, dict) and aux.get("ID"):
                    image_id = aux["ID"]
        if image_id is None:
            raise BuildFailedError("docker build finished without producing an image", "build")
        await on_lines(
            [f"Built {repository}:{tag} ({str(image_id)[:19]})", f"Pushing {repository}:{tag}"],
            "system",
        )

        def push() -> Iterator[dict[str, Any]]:
            return api.push(  # type: ignore[no-any-return]
                repository,
                tag=tag,
                stream=True,
                decode=True,
                auth_config=creds.auth_config() if creds else None,
            )

        digest = None
        async with asyncio.timeout(settings.build_timeout_s):
            async for chunk in stream_in_thread(push):
                if "error" in chunk:
                    detail = str(chunk.get("error") or "")
                    await on_lines(_lines(detail), "stderr")
                    raise BuildFailedError(f"docker push failed: {detail.strip()[:500]}", "push")
                if chunk.get("status") and chunk.get("status") not in (
                    "Preparing",
                    "Waiting",
                    "Pushing",
                ):
                    ident = chunk.get("id")
                    await on_lines([f"{ident + ': ' if ident else ''}{chunk['status']}"], "stdout")
                aux = chunk.get("aux") or {}
                if isinstance(aux, dict) and aux.get("Digest"):
                    digest = str(aux["Digest"])
        if not digest:
            raise BuildFailedError("docker push finished without reporting a digest", "push")
        return digest
    except TimeoutError as exc:
        raise BuildFailedError(
            f"The build did not finish within {settings.build_timeout_s}s", "timeout"
        ) from exc
    except docker.errors.DockerException as exc:
        raise BuildFailedError(f"The build daemon refused the build: {exc}", "builder") from exc
    finally:
        with contextlib.suppress(Exception):
            api.close()


async def ping(settings: Settings) -> bool:
    def _ping() -> bool:
        c = client(settings, 5)
        try:
            return bool(c.ping())
        finally:
            c.close()

    try:
        return await asyncio.to_thread(_ping)
    except Exception:
        return False
