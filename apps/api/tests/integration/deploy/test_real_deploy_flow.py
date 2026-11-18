"""The real thing, in order, against the Compose test server (vps-test): registration over
SSH, real ``docker build`` and push, real containers behind a real Traefik with real ACME
certificates, live logs, webhooks, failed releases, rollback, a confirmed production
release, a custom domain with automatic renewal, and the one-line manual install.

Nothing is simulated: every assertion about a release is checked by fetching the
deployed URL over HTTPS (verified against the ACME test CA's root) or by asking the test
server's own Docker daemon. The tests share one stack and run in file order.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import subprocess
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import websockets

from deployone.mockgithub.samples import SAMPLES
from tests.integration.conftest import (
    Served,
    Stack,
    _stack,
    demo_private_key,
    reachable,
)

pytestmark = [pytest.mark.integration, pytest.mark.deploy]

VPS = "deployone-vps-test-1"
VPS_IP = "10.62.22.31"
BASE = "it.deployone.test"
STAGING = f"staging-shop.{BASE}"
PRODUCTION = f"production-shop.{BASE}"
CUSTOM = f"shop.{BASE}"
REPO = "acme/shop"
STATE: dict[str, Any] = {}


def vps(*cmd: str, check: bool = True) -> str:
    out = subprocess.run(["docker", "exec", VPS, *cmd], capture_output=True, text=True, timeout=300)
    if check and out.returncode != 0:
        raise AssertionError(out.stderr)
    return out.stdout


@pytest.fixture(scope="module")
async def flow(
    database: str, tmp_path_factory: pytest.TempPathFactory, mock_github: Served
) -> AsyncIterator[Stack]:
    if not (reachable(6223) and reachable(6237) and reachable(6216)):
        pytest.skip("the deploy services are not running: make test-integration starts them")
    # A clean server: no release, route or agent left from an earlier run.
    vps(
        "sh",
        "-c",
        "[ -f /var/run/deployone-agent.pid ] && kill $(cat /var/run/deployone-agent.pid); rm -rf /var/lib/deployone /etc/deployone; "
        "if docker info >/dev/null 2>&1; then docker ps -aq --filter label=one.deployone.managed=true | xargs -r docker rm -f; "
        "docker rm -f d1-proxy 2>/dev/null || true; fi",
        check=False,
    )
    async with httpx.AsyncClient() as http:
        for host in (STAGING, PRODUCTION, CUSTOM):
            # Replace, never append: repeated records overflow the DNS answer.
            await http.post("http://127.0.0.1:6255/clear-a", json={"host": host + "."})
            await http.post(
                "http://127.0.0.1:6255/add-a", json={"host": host + ".", "addresses": [VPS_IP]}
            )
    tmp = tmp_path_factory.mktemp("deploy")
    async for s in _stack(database, tmp, mock_github, {}, with_worker=True):
        yield s


async def wait(stack: Stack, path: str, done: Any, timeout_s: float = 300) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = dict(await stack.ok("GET", path))
        if done(last):
            return last
        await asyncio.sleep(1)
    raise AssertionError(f"timed out waiting on {path}: {json.dumps(last)[:1500]}")


async def finished(stack: Stack, deployment_id: str) -> dict[str, Any]:
    return await wait(
        stack,
        f"/api/v1/deployments/{deployment_id}",
        lambda d: d["status"] in ("live", "failed", "refused"),
        600,
    )


async def ca_context() -> ssl.SSLContext:
    async with httpx.AsyncClient(verify=False) as http:  # noqa: S501 the CA's own management endpoint
        root = (await http.get("https://127.0.0.1:6216/roots/0")).text
    ctx = ssl.create_default_context(cadata=root)
    return ctx


async def fetch(host: str, path: str = "/", *, verify: bool = True) -> httpx.Response:
    """GET https://<host><path> on the test server's proxy, verified against the CA."""
    ctx: ssl.SSLContext | bool = await ca_context() if verify else False
    async with httpx.AsyncClient(verify=ctx, timeout=20) as http:
        return await http.get(
            f"https://127.0.0.1:6244{path}",
            headers={"host": host},
            extensions={"sni_hostname": host},
        )


async def version(host: str) -> str:
    deadline = time.monotonic() + 60
    last = ""
    while time.monotonic() < deadline:
        try:
            body = (await fetch(host)).text
            if "data-version>" in body:
                return body.split("data-version>")[1].split("<")[0]
            last = body[:200]
        except (httpx.HTTPError, ssl.SSLError) as exc:
            last = str(exc)
        await asyncio.sleep(2)
    raise AssertionError(f"{host} served no version: {last}")


async def logs(
    stack: Stack, deployment_id: str, kind: str, until: str | None = None, timeout_s: float = 30
) -> list[str]:
    """Read a log stream over the WebSocket, as the dashboard does."""
    url = (
        stack.api_url.replace("http", "ws")
        + f"/api/v1/deployments/{deployment_id}/logs?kind={kind}"
    )
    lines: list[str] = []
    headers = {"authorization": stack.client.headers["authorization"]}
    async with websockets.connect(url, additional_headers=headers) as ws:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            except (TimeoutError, websockets.ConnectionClosed):
                break
            if msg["type"] == "line":
                lines.append(msg["text"])
                if until and until in msg["text"]:
                    break
            elif msg["type"] == "done":
                break
    return lines


async def push(
    stack: Stack, step: int, files: dict[str, str] | None = None, message: str | None = None
) -> None:
    sample_message, sample_files = SAMPLES["northwind/storefront"][step]
    async with httpx.AsyncClient(timeout=60) as http:
        resp = await http.post(
            f"{stack.mock_url}/_mock/push",
            json={
                "full_name": REPO,
                "message": message or sample_message,
                "files": files or sample_files,
            },
        )
        resp.raise_for_status()
        STATE["last_push"] = resp.json()
        assert all(d["status"] == 200 for d in resp.json()["deliveries"]), resp.json()


async def webhook_deployment(stack: Stack, env_id: str, known: set[str]) -> str:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        page = await stack.ok(
            "GET", "/api/v1/deployments", params={"org_id": stack.org_id, "environment_id": env_id}
        )
        new = [d for d in page["items"] if d["id"] not in known]
        if new:
            return str(new[0]["id"])
        await asyncio.sleep(0.5)
    raise AssertionError("the push did not create a deployment")


async def test_a1_register_a_server_over_ssh(flow: Stack) -> None:
    key = demo_private_key()
    assert key, "deploy/compose/.env has no demo SSH key: run make env"
    server = await flow.ok(
        "POST",
        "/api/v1/servers",
        {
            "org_id": flow.org_id,
            "name": "edge-test",
            "host": "127.0.0.1",
            "port": 6223,
            "private_key": key,
            "base_domain": BASE,
        },
        status=201,
    )
    assert "PRIVATE" not in json.dumps(server) and server["key_source"] == "provided"
    await flow.ok("POST", f"/api/v1/servers/{server['id']}/setup", status=202)
    ready = await wait(
        flow, f"/api/v1/servers/{server['id']}", lambda s: s["status"] in ("ready", "failed"), 400
    )
    log = await flow.ok("GET", f"/api/v1/servers/{server['id']}/setup-log")
    text = "\n".join(line["text"] for line in log["lines"])
    assert ready["status"] == "ready", text
    assert ready["docker_version"] and ready["host_key_fingerprint"].startswith("SHA256:")
    assert ready["agent"]["enrolled"] and ready["agent"]["online"]
    assert "Health-checking Docker" in text and "Agent" in text and "Server ready" in text
    assert "d1e_" not in text, "the enrollment token leaked into the setup log"
    assert "running" in vps("sh", "-c", "docker inspect -f '{{.State.Status}}' d1-proxy")
    health = await flow.ok("GET", f"/api/v1/servers/{server['id']}/health", params={"live": "true"})
    assert health["checked_live"] and health["docker"]["server_version"]
    STATE["server"] = server


async def test_a2_build_a_real_image_and_run_it(flow: Stack) -> None:
    await flow.connect_github()
    message, files = SAMPLES["northwind/storefront"][0]
    async with httpx.AsyncClient() as http:
        (
            await http.post(
                f"{flow.mock_url}/_mock/repos",
                json={"full_name": REPO, "private": True, "message": message, "files": files},
            )
        ).raise_for_status()
    project = await flow.project("Shop")
    await flow.ok("POST", f"/api/v1/projects/{project['id']}/repository", {"full_name": REPO})
    staging = await flow.environment(project["id"], STATE["server"]["id"], auto_deploy=True)
    assert staging["hostname"] == STAGING
    await flow.ok(
        "PUT",
        f"/api/v1/environments/{staging['id']}/variables",
        {"key": "PAYMENT_API_KEY", "value": "pk_test_integration_6f2b9a", "is_secret": True},
    )
    await flow.ok(
        "PUT",
        f"/api/v1/environments/{staging['id']}/variables",
        {"key": "APP_GREETING", "value": "Hello from the test suite"},
    )
    d = await flow.ok("POST", "/api/v1/deployments", {"environment_id": staging["id"]}, status=202)
    done = await finished(flow, d["id"])
    assert done["status"] == "live", done
    assert done["build"]["status"] == "succeeded" and done["build"]["image_digest"].startswith(
        "sha256:"
    )
    assert await version(STAGING) == "v1.0.0"
    body = (await fetch(STAGING)).text
    assert "Hello from the test suite" in body
    # The image really is in the registry, and the container really runs on the server.
    async with httpx.AsyncClient() as http:
        tags = (await http.get("http://127.0.0.1:6250/v2/acme/shop/tags/list")).json()
    assert "b1" in tags["tags"]
    assert done["container_name"] in vps("docker", "ps", "--format", "{{.Names}}")
    STATE.update(project=project, staging=staging, first=done)


async def test_a5_a8_build_and_runtime_logs_stream_and_secrets_are_redacted(flow: Stack) -> None:
    first = STATE["first"]
    build = await logs(flow, first["id"], "build")
    assert any("Step" in line or "COPY" in line for line in build), build[:40]
    assert any("Pushed" in line for line in build)
    release = await logs(flow, first["id"], "release")
    assert any("Health check" in line for line in release)
    runtime = await logs(flow, first["id"], "runtime", until="listening on :8080")
    joined = "\n".join(runtime)
    assert "storefront 1.0.0 starting" in joined
    assert "[secret:PAYMENT_API_KEY]" in joined
    assert "pk_test_integration_6f2b9a" not in joined
    # Live: requests made while the stream is followed show up in it.
    before = sum("response:" in line for line in runtime)
    task = asyncio.create_task(logs(flow, first["id"], "runtime", timeout_s=15))
    await asyncio.sleep(2)
    for _ in range(3):
        await fetch(STAGING, "/healthz")
    followed = await task
    assert sum("response:" in line for line in followed) >= before + 3


async def test_webhook_push_deploys_staging(flow: Stack) -> None:
    known = {STATE["first"]["id"]}
    await push(flow, 1)
    dep = await webhook_deployment(flow, STATE["staging"]["id"], known)
    done = await finished(flow, dep)
    assert done["status"] == "live" and done["trigger"] == "webhook"
    assert await version(STAGING) == "v1.1.0"
    STATE["second"] = done


async def test_a6_a_failing_health_check_keeps_the_previous_release(flow: Stack) -> None:
    known = {STATE["first"]["id"], STATE["second"]["id"]}
    await push(flow, 2)
    dep = await webhook_deployment(flow, STATE["staging"]["id"], known)
    done = await finished(flow, dep)
    assert done["status"] == "failed" and done["failure_stage"] == "health", done
    assert await version(STAGING) == "v1.1.0"
    names = vps("docker", "ps", "-a", "--format", "{{.Names}}")
    assert done["container_name"] not in names, "the failed container was left behind"
    env = await flow.ok("GET", f"/api/v1/environments/{STATE['staging']['id']}")
    assert env["current"]["deployment_id"] == STATE["second"]["id"]
    STATE["failed_health"] = done


async def test_a6_a_failing_build_never_touches_the_server(flow: Stack) -> None:
    known = {STATE["first"]["id"], STATE["second"]["id"], STATE["failed_health"]["id"]}
    files = dict(SAMPLES["northwind/storefront"][1][1])
    files["Dockerfile"] = files["Dockerfile"].replace(
        "COPY site /www", "RUN echo 'compiling assets' && exit 3\nCOPY site /www"
    )
    await push(flow, 1, files, "Break the asset step")
    dep = await webhook_deployment(flow, STATE["staging"]["id"], known)
    done = await finished(flow, dep)
    assert done["status"] == "failed" and done["failure_stage"] == "build"
    assert done["build"]["status"] == "failed"
    assert not [
        s
        for s in (await flow.ok("GET", f"/api/v1/deployments/{dep}"))["steps"]
        if s["op"] == "container.run"
    ]
    assert await version(STAGING) == "v1.1.0"


async def test_a7_one_click_rollback_restores_the_previous_version(flow: Stack) -> None:
    rb = await flow.ok("POST", f"/api/v1/deployments/{STATE['first']['id']}/rollback", status=202)
    done = await finished(flow, rb["id"])
    assert done["status"] == "live" and done["kind"] == "rollback"
    assert await version(STAGING) == "v1.0.0"
    second = await flow.ok("GET", f"/api/v1/deployments/{STATE['second']['id']}")
    assert second["status"] == "rolled_back"
    state = vps(
        "docker",
        "inspect",
        "-f",
        "{{.State.Running}}",
        STATE["second"]["container_name"],
        check=False,
    )
    assert "true" not in state, "the replaced container is still running"
    STATE["rollback"] = done


async def test_a3_production_release_through_the_confirmation(flow: Stack) -> None:
    prod = await flow.environment(
        STATE["project"]["id"], STATE["server"]["id"], name="production", kind="production"
    )
    await flow.ok(
        "PUT",
        f"/api/v1/environments/{prod['id']}/variables",
        {"key": "PAYMENT_API_KEY", "value": "pk_live_integration_93c1d", "is_secret": True},
    )
    assert (
        await flow.err("POST", "/api/v1/deployments", {"environment_id": prod["id"]}, status=409)
        == "confirmation_required"
    )
    c = await flow.ok(
        "POST",
        "/api/v1/confirmations",
        {
            "kind": "deploy",
            "environment_id": prod["id"],
            "build_id": STATE["second"]["build"]["id"],
        },
        status=201,
    )
    assert c["payload"]["image"]["digest"] == STATE["second"]["build"]["image_digest"]
    out = await flow.ok(
        "POST",
        f"/api/v1/confirmations/{c['id']}/begin",
        {"confirm_token": c["confirm_token"], "digest": c["digest"]},
    )
    done = await finished(flow, out["deployment_id"])
    assert done["status"] == "live"
    assert await version(PRODUCTION) == "v1.1.0"
    executed = await wait(
        flow,
        f"/api/v1/confirmations/{c['id']}",
        lambda x: x["status"] in ("executed", "failed"),
        30,
    )
    assert executed["status"] == "executed"
    actions = [e["action"] for e in await flow.audit(action="deploy.")]
    assert {"deploy.requested", "deploy.confirmed", "deploy.executed"} <= set(actions)
    STATE["prod"] = prod


async def test_a4_custom_domain_gets_a_real_certificate_and_it_renews(flow: Stack) -> None:
    domain = await flow.ok(
        "POST",
        "/api/v1/domains",
        {"environment_id": STATE["prod"]["id"], "hostname": CUSTOM},
        status=201,
    )

    async def current() -> dict[str, Any]:
        rows = await flow.ok("GET", "/api/v1/domains", params={"org_id": flow.org_id})
        return next(d for d in rows if d["id"] == domain["id"])

    deadline = time.monotonic() + 240
    d = await current()
    while d["status"] not in ("active", "failed") and time.monotonic() < deadline:
        await asyncio.sleep(2)
        d = await current()
    assert d["status"] == "active", d
    assert "Pebble" in (d["cert_issuer"] or "")
    # Verified HTTPS against the CA root: a real, valid certificate for this hostname.
    resp = await fetch(CUSTOM)
    assert resp.status_code == 200 and "v1.1.0" in resp.text
    first_serial = d["cert_serial"]
    # The test CA issues 20-minute certificates: the proxy renews them on its own.
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        await asyncio.sleep(10)
        d = await current()
        if d["cert_renewals"] >= 1 and d["cert_serial"] != first_serial:
            break
    assert d["cert_renewals"] >= 1 and d["cert_serial"] != first_serial, d
    assert (await fetch(CUSTOM)).status_code == 200
    assert "domain.certificate_renewed" in [e["action"] for e in await flow.audit(action="domain.")]


async def test_a12_one_line_install_command(flow: Stack) -> None:
    server = await flow.ok(
        "POST",
        "/api/v1/servers",
        {"org_id": flow.org_id, "name": "edge-manual", "host": "127.0.0.1", "port": 6223},
        status=201,
    )
    cmd = await flow.ok("POST", f"/api/v1/servers/{server['id']}/install-command")
    assert cmd["command"].startswith("curl -fsSL ") and cmd["command"].endswith("| sh")
    out = subprocess.run(
        ["docker", "exec", VPS, "sh", "-c", cmd["command"]],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    ready = await wait(
        flow, f"/api/v1/servers/{server['id']}", lambda s: s["agent"]["enrolled"], 90
    )
    assert ready["status"] == "ready" and ready["agent"]["online"]
    # The link was one-time: it no longer serves an installer.
    url = cmd["command"].split("'")[1].replace("host.docker.internal", "127.0.0.1")
    async with httpx.AsyncClient() as http:
        assert (await http.get(url)).status_code == 404
