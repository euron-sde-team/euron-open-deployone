"""A local stand-in for github.com, for the demo stack and the test suites only.

It serves the handful of REST endpoints DeployOne calls (``/user``, ``/user/repos``,
``/repos/{owner}/{repo}``, branches, commits, hooks) and the repositories themselves over
git's dumb HTTP protocol, so the worker's real ``git clone`` runs against it. Pushes made
through ``POST /_mock/advance`` or ``POST /_mock/push`` create real commits and deliver
real push webhooks, signed with each hook's secret exactly as GitHub signs them.

It is never part of a production deployment: GITHUB_API_URL points at api.github.com
there. Settings come from ``MOCK_GITHUB_*`` environment variables (this is a dev tool with
its own small configuration, not the control plane's).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from deployone.mockgithub.samples import SAMPLES

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Northwind Engineering",
    "GIT_AUTHOR_EMAIL": "engineering@northwind.example",
    "GIT_COMMITTER_NAME": "Northwind Engineering",
    "GIT_COMMITTER_EMAIL": "engineering@northwind.example",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "HOME": "/tmp",
    "LC_ALL": "C",
}


class PushIn(BaseModel):
    full_name: str
    branch: str = "main"
    message: str
    files: dict[str, str] = Field(description="The files the repository holds after the commit")
    deliver: bool = True


class RepoIn(BaseModel):
    full_name: str
    private: bool = False
    message: str = "Initial commit"
    files: dict[str, str]


class AdvanceIn(BaseModel):
    full_name: str
    deliver: bool = True


class MockGitHub:
    def __init__(self, root: Path, public_url: str, tokens: set[str]) -> None:
        self.root = root
        self.public_url = public_url.rstrip("/")
        self.tokens = tokens
        self.state_file = root / "state.json"
        self.state: dict[str, Any] = {"repos": {}, "hooks": {}}
        self.lock = asyncio.Lock()

    # --- storage --------------------------------------------------------------------

    def load(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.state_file.exists():
            self.state = json.loads(self.state_file.read_text())

    def save(self) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(self.state_file)

    def bare(self, full_name: str) -> Path:
        return self.root / "git" / f"{full_name}.git"

    def git(self, *args: str, cwd: Path) -> str:
        env = {**GIT_ENV, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        out = subprocess.run(
            ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True, timeout=60
        )
        return out.stdout.strip()

    def commit(self, full_name: str, branch: str, message: str, files: dict[str, str]) -> str:
        bare = self.bare(full_name)
        if not bare.exists():
            bare.mkdir(parents=True)
            self.git("init", "--bare", "--quiet", "--initial-branch=main", ".", cwd=bare)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "w"
            self.git("clone", "--quiet", str(bare), str(work), cwd=Path(tmp))
            heads = self.git("branch", "-r", cwd=work)
            if f"origin/{branch}" in heads:
                self.git("checkout", "--quiet", branch, cwd=work)
            else:
                self.git("checkout", "--quiet", "-b", branch, cwd=work)
            for child in work.iterdir():
                if child.name != ".git":
                    shutil.rmtree(child) if child.is_dir() else child.unlink()
            for path, content in files.items():
                target = work / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            self.git("add", "-A", cwd=work)
            self.git("commit", "--quiet", "--allow-empty", "-m", message, cwd=work)
            sha = self.git("rev-parse", "HEAD", cwd=work)
            self.git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=work)
        self.git("update-server-info", cwd=bare)
        return sha

    def ensure_samples(self) -> None:
        for full_name, commits in SAMPLES.items():
            if full_name in self.state["repos"]:
                continue
            message, files = commits[0]
            sha = self.commit(full_name, "main", message, files)
            self.state["repos"][full_name] = {
                "private": True,
                "applied": 1,
                "created_at": datetime.now(UTC).isoformat(),
                "pushed_at": datetime.now(UTC).isoformat(),
                "description": f"Northwind {full_name.split('/')[1].replace('-', ' ')}",
                "head": sha,
            }
        self.save()

    # --- views ----------------------------------------------------------------------

    def repo_json(self, full_name: str) -> dict[str, Any]:
        meta = self.state["repos"][full_name]
        owner, name = full_name.split("/", 1)
        return {
            "id": int(hashlib.sha256(full_name.encode()).hexdigest()[:8], 16),
            "name": name,
            "full_name": full_name,
            "owner": {"login": owner},
            "private": meta.get("private", False),
            "description": meta.get("description", ""),
            "html_url": f"{self.public_url}/{full_name}",
            "clone_url": f"{self.public_url}/{full_name}.git",
            "default_branch": "main",
            "pushed_at": meta.get("pushed_at"),
            "permissions": {"admin": True, "push": True, "pull": True},
        }

    async def deliver(
        self, full_name: str, branch: str, before: str, after: str, message: str
    ) -> list[dict[str, Any]]:
        payload = {
            "ref": f"refs/heads/{branch}",
            "before": before,
            "after": after,
            "deleted": False,
            "repository": {"full_name": full_name, "default_branch": "main"},
            "head_commit": {
                "id": after,
                "message": message,
                "author": {"name": GIT_ENV["GIT_AUTHOR_NAME"]},
            },
            "pusher": {"name": "northwind-ci"},
        }
        body = json.dumps(payload).encode()
        results = []
        async with httpx.AsyncClient(timeout=30) as client:
            for hook in self.state["hooks"].get(full_name, []):
                sig = (
                    "sha256=" + hmac.new(hook["secret"].encode(), body, hashlib.sha256).hexdigest()
                )
                try:
                    resp = await client.post(
                        hook["url"],
                        content=body,
                        headers={
                            "content-type": "application/json",
                            "x-github-event": "push",
                            "x-github-delivery": str(uuid.uuid4()),
                            "x-hub-signature-256": sig,
                        },
                    )
                    results.append(
                        {"hook": hook["id"], "status": resp.status_code, "body": resp.text[:2000]}
                    )
                except httpx.HTTPError as exc:
                    results.append({"hook": hook["id"], "status": 0, "body": str(exc)})
        return results


def create_app(
    root: str | None = None, public_url: str | None = None, tokens: str | None = None
) -> FastAPI:
    mock = MockGitHub(
        Path(root or os.environ.get("MOCK_GITHUB_DIR", "/tmp/deployone-mockgithub")),
        public_url or os.environ.get("MOCK_GITHUB_PUBLIC_URL", "http://localhost:6251"),
        {t for t in (tokens or os.environ.get("MOCK_GITHUB_TOKENS", "")).split(",") if t},
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mock.lock:
            await asyncio.to_thread(mock.load)
            await asyncio.to_thread(mock.ensure_samples)
        yield

    app = FastAPI(
        title="DeployOne mock GitHub (local only)",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.mock = mock

    def auth(request: Request, *, required: bool) -> bool:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip() if scheme.lower() in ("bearer", "token") else ""
        if token and token not in mock.tokens:
            raise HTTPException(401, "Bad credentials")
        if required and not token:
            raise HTTPException(401, "Requires authentication")
        return bool(token)

    def visible(full_name: str, authed: bool) -> dict[str, Any]:
        meta = mock.state["repos"].get(full_name)
        if meta is None or (meta.get("private") and not authed):
            raise HTTPException(404, "Not Found")
        return dict(meta)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/user")
    async def user(request: Request) -> dict[str, Any]:
        auth(request, required=True)
        return {"login": "northwind-ci", "id": 1}

    @app.get("/user/repos")
    async def user_repos(request: Request) -> list[dict[str, Any]]:
        auth(request, required=True)
        return [mock.repo_json(n) for n in sorted(mock.state["repos"])]

    @app.get("/repos/{owner}/{name}")
    async def repo(owner: str, name: str, request: Request) -> dict[str, Any]:
        full = f"{owner}/{name}"
        visible(full, auth(request, required=False))
        return mock.repo_json(full)

    @app.get("/repos/{owner}/{name}/branches")
    async def branches(owner: str, name: str, request: Request) -> list[dict[str, Any]]:
        full = f"{owner}/{name}"
        visible(full, auth(request, required=False))
        out = await asyncio.to_thread(
            mock.git,
            "for-each-ref",
            "--format=%(refname:short) %(objectname)",
            "refs/heads",
            cwd=mock.bare(full),
        )
        return [
            {"name": line.split()[0], "commit": {"sha": line.split()[1]}}
            for line in out.splitlines()
            if line
        ]

    @app.get("/repos/{owner}/{name}/commits/{ref}")
    async def commit(owner: str, name: str, ref: str, request: Request) -> dict[str, Any]:
        full = f"{owner}/{name}"
        visible(full, auth(request, required=False))
        try:
            line = await asyncio.to_thread(
                mock.git, "log", "-1", "--format=%H%x00%an%x00%s", ref, cwd=mock.bare(full)
            )
        except subprocess.CalledProcessError as exc:
            raise HTTPException(404, "No commit found") from exc
        sha, author, subject = line.split("\x00")
        return {"sha": sha, "commit": {"message": subject, "author": {"name": author}}}

    @app.post("/repos/{owner}/{name}/hooks", status_code=201)
    async def create_hook(owner: str, name: str, request: Request) -> dict[str, Any]:
        full = f"{owner}/{name}"
        visible(full, auth(request, required=True))
        body = await request.json()
        hook = {
            "id": len(mock.state["hooks"].get(full, [])) + 1000,
            "url": body["config"]["url"],
            "secret": body["config"].get("secret", ""),
            "events": body.get("events", ["push"]),
        }
        async with mock.lock:
            mock.state["hooks"].setdefault(full, []).append(hook)
            await asyncio.to_thread(mock.save)
        return {
            "id": hook["id"],
            "active": True,
            "events": hook["events"],
            "config": {"url": hook["url"]},
        }

    @app.delete("/repos/{owner}/{name}/hooks/{hook_id}", status_code=204)
    async def delete_hook(owner: str, name: str, hook_id: int, request: Request) -> JSONResponse:
        full = f"{owner}/{name}"
        visible(full, auth(request, required=True))
        async with mock.lock:
            mock.state["hooks"][full] = [
                h for h in mock.state["hooks"].get(full, []) if h["id"] != hook_id
            ]
            await asyncio.to_thread(mock.save)
        return JSONResponse(None, status_code=204)

    @app.get("/{owner}/{name}.git/{path:path}")
    async def git_dumb_http(owner: str, name: str, path: str, request: Request) -> FileResponse:
        full = f"{owner}/{name}"
        meta = mock.state["repos"].get(full)
        if meta is None:
            raise HTTPException(404, "Not Found")
        if meta.get("private") and not _basic_token(request, mock.tokens):
            # git only asks for credentials (GIT_ASKPASS) after a 401 with a challenge.
            raise HTTPException(
                401, "Authentication required", headers={"WWW-Authenticate": 'Basic realm="GitHub"'}
            )
        base = mock.bare(full).resolve()
        target = (base / path).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise HTTPException(404, "Not Found")
        return FileResponse(target)

    @app.post("/_mock/repos", status_code=201)
    async def create_repo(body: RepoIn) -> dict[str, Any]:
        async with mock.lock:
            sha = await asyncio.to_thread(
                mock.commit, body.full_name, "main", body.message, body.files
            )
            mock.state["repos"][body.full_name] = {
                "private": body.private,
                "applied": 1,
                "pushed_at": datetime.now(UTC).isoformat(),
                "head": sha,
                "description": "",
            }
            await asyncio.to_thread(mock.save)
        return {"sha": sha, **mock.repo_json(body.full_name)}

    @app.post("/_mock/push")
    async def push(body: PushIn) -> dict[str, Any]:
        async with mock.lock:
            meta = mock.state["repos"].get(body.full_name)
            if meta is None:
                raise HTTPException(404, "Not Found")
            before = meta.get("head", "0" * 40)
            sha = await asyncio.to_thread(
                mock.commit, body.full_name, body.branch, body.message, body.files
            )
            meta["head"], meta["pushed_at"] = sha, datetime.now(UTC).isoformat()
            await asyncio.to_thread(mock.save)
        deliveries = (
            await mock.deliver(body.full_name, body.branch, before, sha, body.message)
            if body.deliver
            else []
        )
        return {"sha": sha, "deliveries": deliveries}

    @app.post("/_mock/advance")
    async def advance(body: AdvanceIn) -> dict[str, Any]:
        """Apply the next prepared sample commit (see samples.py) and deliver the push."""
        commits = SAMPLES.get(body.full_name)
        meta = mock.state["repos"].get(body.full_name)
        if commits is None or meta is None:
            raise HTTPException(404, "Not a sample repository")
        index = int(meta.get("applied", 1))
        if index >= len(commits):
            raise HTTPException(409, "No more sample commits")
        message, files = commits[index]
        result = await push(
            PushIn(full_name=body.full_name, message=message, files=files, deliver=body.deliver)
        )
        async with mock.lock:
            meta["applied"] = index + 1
            await asyncio.to_thread(mock.save)
        return {**result, "message": message, "step": index + 1}

    @app.get("/_mock/files/{owner}/{name}")
    async def files(owner: str, name: str, ref: str = "main") -> dict[str, str]:
        """The files a branch holds now (tests build their next commit from them)."""
        bare = mock.bare(f"{owner}/{name}")
        if not bare.exists():
            raise HTTPException(404, "Not Found")
        listing = await asyncio.to_thread(mock.git, "ls-tree", "-r", "--name-only", ref, cwd=bare)
        out: dict[str, str] = {}
        for path in listing.splitlines():
            out[path] = await asyncio.to_thread(mock.git, "show", f"{ref}:{path}", cwd=bare) + "\n"
        return out

    @app.get("/_mock/hooks")
    async def hooks() -> dict[str, Any]:
        return {
            k: [{"id": h["id"], "url": h["url"]} for h in v] for k, v in mock.state["hooks"].items()
        }

    return app


def _basic_token(request: Request, tokens: set[str]) -> bool:
    """git sends the GIT_ASKPASS answer as HTTP basic auth (x-access-token:<token>)."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        _, _, password = base64.b64decode(header[6:]).decode().partition(":")
    except ValueError:
        return False
    return password in tokens
