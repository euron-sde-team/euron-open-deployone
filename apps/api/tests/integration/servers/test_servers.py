from __future__ import annotations

import pytest

from tests.integration.conftest import Stack, demo_private_key
from tests.integration.helpers import sql

pytestmark = pytest.mark.integration


async def test_generated_key_is_returned_public_only_and_sealed(stack: Stack) -> None:
    s = await stack.server(
        name="edge-a", labels=["EU-West", "prod"], base_domain="*.Apps.Example.test"
    )
    assert s["key_source"] == "generated" and s["ssh_public_key"].startswith("ssh-ed25519 ")
    assert s["authorize_command"].endswith(
        ">> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
    )
    assert s["labels"] == ["eu-west", "prod"] and s["base_domain"] == "apps.example.test"
    assert s["status"] == "pending" and s["agent"] == {
        **s["agent"],
        "enrolled": False,
        "online": False,
    }
    rows = await sql(
        stack.settings.database_url,
        "SELECT ssh_private_key_sealed FROM servers WHERE id = :i",
        i=s["id"],
    )
    assert b"PRIVATE KEY" not in bytes(rows[0][0])
    listed = await stack.ok("GET", "/api/v1/servers", params={"org_id": stack.org_id})
    assert [x["name"] for x in listed] == ["edge-a"]


async def test_provided_keys_are_validated(stack: Stack) -> None:
    key = demo_private_key()
    if key:
        s = await stack.server(name="edge-b", private_key=key)
        assert s["key_source"] == "provided"
    code = await stack.err(
        "POST",
        "/api/v1/servers",
        {
            "org_id": stack.org_id,
            "name": "bad",
            "host": "203.0.113.1",
            "private_key": "-----BEGIN NONSENSE-----",
        },
    )
    assert code == "invalid_private_key"


@pytest.mark.parametrize(
    "host", ["169.254.169.254", "metadata.google.internal", "http://x", "a,b", "0xa9fea9fe"]
)
async def test_metadata_and_malformed_hosts_are_refused(stack: Stack, host: str) -> None:
    assert (
        await stack.err(
            "POST",
            "/api/v1/servers",
            {"org_id": stack.org_id, "name": "x", "host": host},
            status=422,
        )
        == "validation_error"
    )


async def test_names_updates_and_deletion(stack: Stack) -> None:
    s = await stack.server(name="edge-c")
    assert (
        await stack.err(
            "POST",
            "/api/v1/servers",
            {"org_id": stack.org_id, "name": "EDGE-C", "host": "203.0.113.2"},
            status=409,
        )
        == "server_name_taken"
    )
    out = await stack.ok(
        "PATCH", f"/api/v1/servers/{s['id']}", {"name": "edge-renamed", "labels": ["gpu"]}
    )
    assert out["name"] == "edge-renamed" and out["labels"] == ["gpu"]
    project = await stack.project()
    await stack.environment(project["id"], s["id"])
    assert await stack.err("DELETE", f"/api/v1/servers/{s['id']}", status=409) == "server_in_use"
    other = await stack.server(name="edge-d")
    await stack.ok("DELETE", f"/api/v1/servers/{other['id']}", status=204)


async def test_setup_and_health_without_an_agent(stack: Stack) -> None:
    s = await stack.server(name="edge-e")
    out = await stack.ok("POST", f"/api/v1/servers/{s['id']}/setup", status=202)
    assert out["status"] == "connecting"
    health = await stack.ok("GET", f"/api/v1/servers/{s['id']}/health", params={"live": "true"})
    assert health["agent_online"] is False and health["checked_live"] is False
    log = await stack.ok("GET", f"/api/v1/servers/{s['id']}/setup-log")
    assert log == {"lines": [], "done": False, "source": "live"}
    assert "server.setup_requested" in [e["action"] for e in await stack.audit(action="server.")]
