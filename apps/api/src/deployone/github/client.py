"""A small typed client for the GitHub REST API calls DeployOne makes. The base URL is
``GITHUB_API_URL`` (api.github.com, a GitHub Enterprise Server, or the mock GitHub the
local stack and the tests run)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from deployone.core import metrics
from deployone.core.errors import AppError, NotFoundError, UpstreamError


class GitHubAuthError(AppError):
    status_code = 422
    code = "github_token_rejected"


@dataclass(frozen=True)
class GitHubRepo:
    full_name: str
    clone_url: str
    html_url: str
    default_branch: str
    private: bool
    description: str
    pushed_at: str | None
    can_admin: bool


@dataclass(frozen=True)
class GitHubCommit:
    sha: str
    message: str
    author: str


class GitHubClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str, token: str | None) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._headers = {
            "accept": "application/vnd.github+json",
            "x-github-api-version": "2022-11-28",
        }
        if token:
            self._headers["authorization"] = f"Bearer {token}"

    async def _call(
        self, method: str, path: str, json: Any = None, params: dict[str, Any] | None = None
    ) -> Any:
        try:
            resp = await self._http.request(
                method, f"{self._base}{path}", headers=self._headers, json=json, params=params
            )
        except httpx.HTTPError as exc:
            metrics.DEPENDENCY_ERRORS.labels("github", method.lower()).inc()
            raise UpstreamError(
                "GitHub did not answer. Check GITHUB_API_URL and the network",
                code="github_unreachable",
            ) from exc
        if resp.status_code == 401:
            raise GitHubAuthError("GitHub rejected the token. Create a new one and connect again")
        if resp.status_code == 404:
            raise NotFoundError(
                "GitHub has no such repository, or the token cannot see it", code="github_not_found"
            )
        if resp.status_code == 403:
            raise AppError(
                "The GitHub token lacks a permission this needs (repository read, and webhooks to "
                "create one)",
                code="github_forbidden",
            )
        if resp.status_code >= 400:
            metrics.DEPENDENCY_ERRORS.labels("github", method.lower()).inc()
            raise UpstreamError(f"GitHub answered {resp.status_code}", code="github_error")
        return resp.json() if resp.content else None

    async def user(self) -> str:
        data = await self._call("GET", "/user")
        return str(data["login"])

    @staticmethod
    def _repo(d: dict[str, Any]) -> GitHubRepo:
        perms = d.get("permissions") or {}
        return GitHubRepo(
            full_name=str(d["full_name"]),
            clone_url=str(d["clone_url"]),
            html_url=str(d["html_url"]),
            default_branch=str(d.get("default_branch") or "main"),
            private=bool(d.get("private")),
            description=str(d.get("description") or ""),
            pushed_at=d.get("pushed_at"),
            can_admin=bool(perms.get("admin", False)),
        )

    async def repos(self) -> list[GitHubRepo]:
        data = await self._call("GET", "/user/repos", params={"per_page": 100, "sort": "pushed"})
        return [self._repo(d) for d in data]

    async def repo(self, full_name: str) -> GitHubRepo:
        return self._repo(await self._call("GET", f"/repos/{full_name}"))

    async def branches(self, full_name: str) -> list[str]:
        data = await self._call("GET", f"/repos/{full_name}/branches", params={"per_page": 100})
        return [str(b["name"]) for b in data]

    async def commit(self, full_name: str, ref: str) -> GitHubCommit:
        data = await self._call("GET", f"/repos/{full_name}/commits/{ref}")
        commit = data.get("commit") or {}
        author = (
            (commit.get("author") or {}).get("name")
            or (data.get("author") or {}).get("login")
            or ""
        )
        return GitHubCommit(
            sha=str(data["sha"]), message=str(commit.get("message") or ""), author=str(author)
        )

    async def create_hook(self, full_name: str, url: str, secret: str) -> str:
        data = await self._call(
            "POST",
            f"/repos/{full_name}/hooks",
            json={
                "name": "web",
                "active": True,
                "events": ["push"],
                "config": {
                    "url": url,
                    "content_type": "json",
                    "secret": secret,
                    "insecure_ssl": "0",
                },
            },
        )
        return str(data["id"])

    async def delete_hook(self, full_name: str, hook_id: str) -> None:
        await self._call("DELETE", f"/repos/{full_name}/hooks/{hook_id}")
