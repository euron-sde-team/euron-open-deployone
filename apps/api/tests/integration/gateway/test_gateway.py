"""A9: the agent only accepts narrowly scoped, authenticated operations, and nothing accepts
a command from anyone. Here a client speaks the agent's protocol against the real gateway
(the real agent is exercised by the deploy suite and the Go tests)."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from tests.integration.conftest import Stack
from tests.integration.helpers import insert_build, sql

pytestmark = pytest.mark.integration


async def enrolled(stack: Stack, name: str = "edge") -> dict[str, Any]:
    server = await stack.server(name=f"{name}-{uuid.uuid4().hex[:6]}")
    cmd = await stack.ok("POST", f"/api/v1/servers/{server['id']}/install-command")
    token = cmd["command"].split("token=")[1].split("'")[0]
    async with httpx.AsyncClient(base_url=stack.gateway_url) as gw:
        r = await gw.post(
            "/agent/v1/enroll",
            json={"enrollment_token": token, "hostname": name, "version": "0.1.0"},
        )
        assert r.status_code == 200, r.text
        creds = r.json()
    return {"server": server, "token": token, "creds": creds, "command": cmd["command"]}


def agent_client(stack: Stack, creds: dict[str, Any]) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=stack.gateway_url,
        timeout=60,
        headers={
            "authorization": f"Bearer {creds['agent_secret']}",
            "x-deployone-agent": creds["agent_id"],
        },
    )


async def queue(
    stack: Stack,
    server_id: str,
    op: str,
    params: dict[str, Any],
    secrets: dict[str, Any] | None = None,
    deployment_id: str | None = None,
) -> str:
    from deployone.agents import service as agents
    from deployone.core.container import Container
    from deployone.core.scope import OrgScope

    c = Container.build(stack.settings)
    try:
        async with c.db.sessionmaker() as session:
            job = await agents.enqueue(
                c,
                session,
                OrgScope(uuid.UUID(stack.org_id)),
                uuid.UUID(server_id),
                op,
                params,
                secrets=secrets,
                deployment_id=uuid.UUID(deployment_id) if deployment_id else None,
            )
            return str(job.id)
    finally:
        await c.close()


async def test_install_script_and_one_time_enrollment(stack: Stack) -> None:
    server = await stack.server()
    cmd = await stack.ok("POST", f"/api/v1/servers/{server['id']}/install-command")
    token = cmd["command"].split("token=")[1].split("'")[0]
    assert token.startswith("d1e_")
    async with httpx.AsyncClient(base_url=stack.gateway_url) as gw:
        script = await gw.get("/agent/v1/install.sh", params={"token": token})
        assert script.status_code == 200 and token in script.text and "set -e" in script.text
        assert (
            await gw.get("/agent/v1/install.sh", params={"token": "d1e_" + "x" * 30})
        ).status_code == 404
        bad = await gw.post("/agent/v1/enroll", json={"enrollment_token": "d1e_" + "y" * 30})
        assert bad.status_code == 401 and bad.json()["error"]["code"] == "enrollment_refused"
        ok = await gw.post(
            "/agent/v1/enroll",
            json={"enrollment_token": token, "hostname": "edge", "version": "0.1.0"},
        )
        assert ok.status_code == 200 and ok.json()["agent_secret"].startswith("d1a_")
        again = await gw.post("/agent/v1/enroll", json={"enrollment_token": token})
        assert again.status_code == 401
        assert (await gw.get("/agent/v1/install.sh", params={"token": token})).status_code == 404
        assert (await gw.get("/agent/v1/download/windows-x86")).status_code == 404
        binary = await gw.get("/agent/v1/download/linux-arm64")
        assert binary.status_code == 200 and binary.content[:4] == b"\x7fELF"
    detail = await stack.ok("GET", f"/api/v1/servers/{server['id']}")
    assert detail["status"] == "ready" and detail["agent"]["enrolled"]
    rows = await sql(
        stack.settings.database_url,
        "SELECT secret_hash, enrollment_token_hash FROM server_agents WHERE server_id = :s",
        s=server["id"],
    )
    assert rows[0][0] and len(rows[0][0]) == 64 and rows[0][1] is None


async def test_every_agent_call_needs_its_own_credential(stack: Stack) -> None:
    a = await enrolled(stack)
    async with httpx.AsyncClient(base_url=stack.gateway_url) as anon:
        for method, path in (
            ("GET", "/agent/v1/jobs/next?wait=0"),
            ("POST", "/agent/v1/heartbeat"),
            ("POST", "/agent/v1/logs"),
            ("POST", f"/agent/v1/jobs/{uuid.uuid4()}/result"),
        ):
            r = await anon.request(method, path, json={})
            assert r.status_code == 401, path
        forged = {
            "authorization": "Bearer d1a_" + "z" * 43,
            "x-deployone-agent": a["creds"]["agent_id"],
        }
        assert (await anon.get("/agent/v1/jobs/next?wait=0", headers=forged)).status_code == 401
        wrong_id = {
            "authorization": f"Bearer {a['creds']['agent_secret']}",
            "x-deployone-agent": str(uuid.uuid4()),
        }
        assert (await anon.get("/agent/v1/jobs/next?wait=0", headers=wrong_id)).status_code == 401
    async with agent_client(stack, a["creds"]) as agent:
        assert (await agent.get("/agent/v1/jobs/next?wait=0")).status_code == 204
        hb = await agent.post(
            "/agent/v1/heartbeat",
            json={"version": "0.1.0", "docker": {"server_version": "27.5.1"}, "containers": 2},
        )
        assert hb.status_code == 200
    # Re-registering revokes the old credential at once.
    await stack.ok("POST", f"/api/v1/servers/{a['server']['id']}/install-command")
    async with agent_client(stack, a["creds"]) as agent:
        assert (await agent.get("/agent/v1/jobs/next?wait=0")).status_code == 401


async def test_operations_are_signed_scoped_and_secrets_only_travel_at_delivery(
    stack: Stack,
) -> None:
    a = await enrolled(stack, "edge-a")
    b = await enrolled(stack, "edge-b")
    params = {
        "name": "d1-shop-1",
        "image": "registry:5000/acme/shop:b1",
        "deployment_id": str(uuid.uuid4()),
        "container_port": 8080,
        "env": {"PLAIN": "1"},
    }
    job_id = await queue(
        stack,
        a["server"]["id"],
        "container.run",
        params,
        secrets={"env": {"API_KEY": "sealed-secret-value-1"}},
    )
    rows = await sql(
        stack.settings.database_url,
        "SELECT params::text, sealed_secrets FROM agent_jobs WHERE id = :j",
        j=job_id,
    )
    assert "sealed-secret-value-1" not in rows[0][0] and b"sealed-secret-value-1" not in bytes(
        rows[0][1]
    )
    async with agent_client(stack, b["creds"]) as other:
        assert (await other.get("/agent/v1/jobs/next?wait=0")).status_code == 204
    async with agent_client(stack, a["creds"]) as agent:
        r = await agent.get("/agent/v1/jobs/next?wait=2")
        assert r.status_code == 200
        env = r.json()
        payload = base64.b64decode(env["payload"])
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(a["creds"]["signing_key"]))
        key.verify(base64.b64decode(env["signature"]), payload)
        job = json.loads(payload)
        assert (
            job["id"] == job_id
            and job["server_id"] == a["server"]["id"]
            and job["op"] == "container.run"
        )
        assert job["params"]["env"] == {"PLAIN": "1", "API_KEY": "sealed-secret-value-1"}
        assert (await agent.get("/agent/v1/jobs/next?wait=0")).status_code == 204, "delivered twice"
    async with agent_client(stack, b["creds"]) as other:
        r = await other.post(f"/agent/v1/jobs/{job_id}/result", json={"ok": True, "result": {}})
        assert r.status_code == 404, "another server completed this server's operation"
    async with agent_client(stack, a["creds"]) as agent:
        r = await agent.post(
            f"/agent/v1/jobs/{job_id}/result", json={"ok": True, "result": {"host_port": 32768}}
        )
        assert r.status_code == 200
        assert (
            await agent.post(f"/agent/v1/jobs/{job_id}/result", json={"ok": True})
        ).status_code == 404
    rows = await sql(
        stack.settings.database_url,
        "SELECT status, sealed_secrets FROM agent_jobs WHERE id = :j",
        j=job_id,
    )
    assert rows[0][0] == "succeeded" and rows[0][1] is None


async def test_invalid_operations_are_refused_before_queueing(stack: Stack) -> None:
    from pydantic import ValidationError

    a = await enrolled(stack)
    bad = [
        ("shell.exec", {"cmd": "id"}),
        (
            "container.run",
            {
                "name": "nginx",
                "image": "registry:5000/x:y",
                "deployment_id": "d",
                "container_port": 80,
            },
        ),
        (
            "container.run",
            {
                "name": "d1-x",
                "image": "registry:5000/x:y",
                "deployment_id": "d",
                "container_port": 80,
                "privileged": True,
            },
        ),
        (
            "proxy.route",
            {"route_id": "../../etc", "hosts": ["a.test"], "upstream_port": 1, "proxy": {}},
        ),
        ("proxy.probe", {"host": "a b", "path": "/"}),
    ]
    for op, params in bad:
        with pytest.raises((ValueError, ValidationError)):
            await queue(stack, a["server"]["id"], op, params)
    with pytest.raises(Exception, match="ck_agent_jobs_op"):
        await sql(
            stack.settings.database_url,
            "INSERT INTO agent_jobs (id, org_id, server_id, op, params, status, created_at, expires_at) "
            "VALUES (:i, :o, :s, 'shell.exec', '{}', 'queued', now(), now() + interval '1 minute')",
            i=str(uuid.uuid4()),
            o=stack.org_id,
            s=a["server"]["id"],
        )


async def test_runtime_logs_are_redacted_and_scoped_to_the_agents_server(stack: Stack) -> None:
    a = await enrolled(stack, "edge-a")
    b = await enrolled(stack, "edge-b")
    project = await stack.project()
    env = await stack.environment(project["id"], a["server"]["id"])
    await stack.ok(
        "PUT",
        f"/api/v1/environments/{env['id']}/variables",
        {"key": "API_KEY", "value": "shh-very-secret-42", "is_secret": True},
    )
    build_id = await insert_build(stack.settings.database_url, stack.org_id, project["id"])
    dep = await stack.ok(
        "POST",
        "/api/v1/deployments",
        {"environment_id": env["id"], "build_id": build_id},
        status=202,
    )
    line = {
        "deployment_id": dep["id"],
        "stream": "stdout",
        "ts": 0,
        "text": "booting with key shh-very-secret-42",
    }
    async with agent_client(stack, b["creds"]) as other:
        r = await other.post("/agent/v1/logs", json={"entries": [line]})
        assert r.json() == {"accepted": 0, "ignored": 1}
    async with agent_client(stack, a["creds"]) as agent:
        r = await agent.post("/agent/v1/logs", json={"entries": [line]})
        assert r.json()["accepted"] == 1
    page = await stack.ok(
        "GET", f"/api/v1/deployments/{dep['id']}/logs/history", params={"kind": "runtime"}
    )
    assert [x["text"] for x in page["lines"]] == ["booting with key [secret:API_KEY]"]


async def test_the_gateway_exposes_only_agent_routes(stack: Stack) -> None:
    from fastapi.openapi.utils import get_openapi

    from deployone.gateway.app import create_gateway_app

    app = create_gateway_app(stack.settings)
    every = sorted(get_openapi(title="gateway", version="0", routes=app.routes)["paths"])
    assert {"/healthz", "/readyz"} <= set(every)
    paths = [p for p in every if p not in ("/healthz", "/readyz")]
    assert paths == [
        "/agent/v1/download/{platform}",
        "/agent/v1/enroll",
        "/agent/v1/heartbeat",
        "/agent/v1/install.sh",
        "/agent/v1/jobs/next",
        "/agent/v1/jobs/{job_id}/result",
        "/agent/v1/logs",
    ]
    async with httpx.AsyncClient(base_url=stack.gateway_url) as gw:
        assert (await gw.get("/api/v1/orgs")).status_code == 404
        assert (await gw.post("/agent/v1/exec", json={"cmd": "id"})).status_code in (404, 405)
