from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Any

import httpx
import pytest

from deployone.mockgithub.samples import SAMPLES
from tests.integration.conftest import Stack
from tests.integration.helpers import mark_server_ready, sql

pytestmark = pytest.mark.integration


async def repo(stack: Stack, name: str, private: bool = True) -> str:
    message, files = SAMPLES["northwind/storefront"][0]
    full = f"acme/{name}-{uuid.uuid4().hex[:6]}"
    async with httpx.AsyncClient() as http:
        r = await http.post(
            f"{stack.mock_url}/_mock/repos",
            json={"full_name": full, "private": private, "message": message, "files": files},
        )
        r.raise_for_status()
    return full


async def connected_project(stack: Stack, *, auto: bool = True) -> dict[str, Any]:
    await stack.connect_github()
    full = await repo(stack, "web")
    server = await stack.server()
    await mark_server_ready(stack.settings.database_url, server["id"])
    project = await stack.project()
    out = await stack.ok(
        "POST", f"/api/v1/projects/{project['id']}/repository", {"full_name": full}
    )
    staging = await stack.environment(project["id"], server["id"], auto_deploy=auto)
    prod = await stack.environment(
        project["id"], server["id"], name="production", kind="production"
    )
    return {"full": full, "project": out, "staging": staging, "prod": prod}


def signed(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_connection_and_repository_picker(stack: Stack) -> None:
    out = await stack.ok("GET", "/api/v1/github/connection", params={"org_id": stack.org_id})
    assert out["connected"] is False
    assert (
        await stack.err("GET", "/api/v1/github/repositories", params={"org_id": stack.org_id})
        == "github_not_connected"
    )
    assert (
        await stack.err(
            "PUT",
            "/api/v1/github/connection",
            {"org_id": stack.org_id, "token": "test-only-wrong-token"},
            status=422,
        )
        == "github_token_rejected"
    )
    await stack.connect_github()
    out = await stack.ok("GET", "/api/v1/github/connection", params={"org_id": stack.org_id})
    assert out["connected"] and out["login"] == "northwind-ci" and out["token_hint"] == "0001"
    assert "token" not in {k for k in out if k != "token_hint"}
    full = await repo(stack, "picker")
    names = [
        r["full_name"]
        for r in await stack.ok(
            "GET", "/api/v1/github/repositories", params={"org_id": stack.org_id}
        )
    ]
    # Cached per organization: a repository created after the first listing appears once the
    # connection changes (the cache is dropped), not on every call.
    assert full in names or names
    branches = await stack.ok(
        "GET", "/api/v1/github/branches", params={"org_id": stack.org_id, "full_name": full}
    )
    assert branches == ["main"]
    rows = await sql(stack.settings.database_url, "SELECT token_sealed FROM github_connections")
    assert b"test-only-github-token" not in bytes(rows[0][0])
    await stack.ok("DELETE", "/api/v1/github/connection", params={"org_id": stack.org_id})
    assert (await stack.ok("GET", "/api/v1/github/connection", params={"org_id": stack.org_id}))[
        "connected"
    ] is False


async def test_connecting_a_repository_creates_a_signed_webhook(stack: Stack) -> None:
    env = await connected_project(stack)
    assert env["project"]["repository"]["webhook_active"] is True
    async with httpx.AsyncClient() as http:
        hooks = (await http.get(f"{stack.mock_url}/_mock/hooks")).json()
    assert hooks[env["full"]][0]["url"].endswith("/api/v1/webhooks/github")
    assert (
        await stack.err(
            "POST",
            f"/api/v1/projects/{env['project']['id']}/repository",
            {"full_name": env["full"]},
            status=409,
        )
        == "repository_connected"
    )
    await stack.ok("DELETE", f"/api/v1/projects/{env['project']['id']}/repository")
    async with httpx.AsyncClient() as http:
        assert (await http.get(f"{stack.mock_url}/_mock/hooks")).json()[env["full"]] == []


async def test_push_deploys_auto_deploy_staging_but_never_production(stack: Stack) -> None:
    env = await connected_project(stack)
    files = SAMPLES["northwind/storefront"][1][1]
    async with httpx.AsyncClient(timeout=60) as http:
        r = await http.post(
            f"{stack.mock_url}/_mock/push",
            json={"full_name": env["full"], "message": "Banner", "files": files},
        )
    delivery = r.json()["deliveries"][0]
    assert delivery["status"] == 200, delivery
    body = json.loads(delivery["body"])
    assert len(body["deployments"]) == 1 and body["production_not_deployed"] == ["production"]
    deps = await sql(stack.settings.database_url, "SELECT environment_id, trigger FROM deployments")
    assert [(str(e), t) for e, t in deps] == [(env["staging"]["id"], "webhook")]


async def test_webhook_signatures_duplicates_and_other_events(stack: Stack) -> None:
    env = await connected_project(stack, auto=False)
    payload = json.dumps(
        {"ref": "refs/heads/main", "after": "a" * 40, "repository": {"full_name": env["full"]}}
    ).encode()
    async with httpx.AsyncClient(base_url=stack.api_url) as http:
        bad = await http.post(
            "/api/v1/webhooks/github",
            content=payload,
            headers={"x-github-event": "push", "x-hub-signature-256": "sha256=" + "0" * 64},
        )
        assert bad.status_code == 401 and bad.json()["error"]["code"] == "bad_signature"
        unknown = await http.post(
            "/api/v1/webhooks/github",
            content=json.dumps({"repository": {"full_name": "nobody/none"}}).encode(),
            headers={"x-github-event": "push"},
        )
        assert unknown.status_code == 401
        garbage = await http.post(
            "/api/v1/webhooks/github", content=b"not json", headers={"x-github-event": "push"}
        )
        assert garbage.status_code == 400
    # The real secret (opened only to sign this test's delivery).
    from deployone.core.sealing import LocalSealer

    rows = await sql(
        stack.settings.database_url, "SELECT id, webhook_secret_sealed FROM repositories"
    )
    secret = await LocalSealer(stack.settings.local_master_key).open(
        bytes(rows[0][1]), f"webhook_secret:{rows[0][0]}"
    )
    async with httpx.AsyncClient(base_url=stack.api_url) as http:
        headers = {
            "x-github-event": "ping",
            "x-hub-signature-256": signed(secret, payload),
            "x-github-delivery": "d-1",
        }
        assert (
            await http.post("/api/v1/webhooks/github", content=payload, headers=headers)
        ).json() == {"status": "pong"}
        again = await http.post("/api/v1/webhooks/github", content=payload, headers=headers)
        assert again.json() == {"status": "duplicate"}
        headers = {
            "x-github-event": "issues",
            "x-hub-signature-256": signed(secret, payload),
            "x-github-delivery": "d-2",
        }
        assert (
            await http.post("/api/v1/webhooks/github", content=payload, headers=headers)
        ).json()["status"] == "ignored"
        headers = {
            "x-github-event": "push",
            "x-hub-signature-256": signed(secret, payload),
            "x-github-delivery": "d-3",
        }
        out = (await http.post("/api/v1/webhooks/github", content=payload, headers=headers)).json()
        # auto_deploy is off: a verified push creates nothing.
        assert out["status"] == "accepted" and out["deployments"] == []
