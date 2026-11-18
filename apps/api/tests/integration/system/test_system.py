from __future__ import annotations

import httpx
import pytest

from tests.integration.conftest import Stack
from tests.integration.helpers import sql

pytestmark = pytest.mark.integration


async def test_health_readiness_metrics_and_meta(stack: Stack) -> None:
    async with httpx.AsyncClient(base_url=stack.api_url) as c:
        assert (await c.get("/healthz")).json() == {"status": "ok"}
        ready = (await c.get("/readyz")).json()
        assert (
            ready["status"] == "ready"
            and ready["checks"]["postgres"]["ok"]
            and ready["checks"]["redis"]["ok"]
        )
        metrics = (await c.get("/metrics")).text
        assert "deployone_http_requests_total" in metrics
        meta = (await c.get("/api/v1/meta")).json()
        assert meta["name"] == "Euron Open DeployOne" and meta["version"] == "0.1.0"
        r = await c.get("/api/v1/does-not-exist")
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-request-id"]
    async with httpx.AsyncClient(base_url=stack.gateway_url) as g:
        assert (await g.get("/healthz")).status_code == 200


async def test_system_view_is_for_instance_administrators(stack: Stack) -> None:
    assert await stack.err("GET", "/api/v1/system", status=403) == "insufficient_role"
    await sql(stack.settings.database_url, "UPDATE users SET role = 'admin'")
    out = await stack.ok("GET", "/api/v1/system")
    assert out["counts"]["organizations"] == 1 and isinstance(out["builder_reachable"], bool)


@pytest.mark.parametrize("settings_overrides", [{"max_body_bytes": 20_000}])
async def test_errors_have_one_shape_and_bodies_are_limited(stack: Stack) -> None:
    r = await stack.client.post("/api/v1/projects", json={"org_id": "not-a-uuid", "name": ""})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
    r = await stack.client.post(
        "/api/v1/projects", content=b"x" * 30_000, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


async def test_audit_log_is_append_only(stack: Stack) -> None:
    await stack.project()
    entries = await stack.audit()
    assert entries and entries[0]["action"] == "project.created"
    with pytest.raises(Exception, match="append-only"):
        await sql(stack.settings.database_url, "UPDATE audit_logs SET action = 'x'")
    with pytest.raises(Exception, match="append-only"):
        await sql(stack.settings.database_url, "DELETE FROM audit_logs")
    page = await stack.ok("GET", "/api/v1/audit", params={"org_id": stack.org_id, "limit": 1})
    assert page["next_cursor"]
