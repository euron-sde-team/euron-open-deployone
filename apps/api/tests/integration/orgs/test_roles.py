"""A11: several people collaborate with role-based permissions. A non-admin cannot register
servers, connect GitHub, create projects or touch production; a deployer can deploy and
roll back staging; a viewer can only read."""

from __future__ import annotations

import pytest

from tests.integration.conftest import MOCK_TOKEN, Stack
from tests.integration.helpers import insert_build, mark_server_ready

pytestmark = pytest.mark.integration


async def test_roles_decide_what_each_person_may_do(stack: Stack) -> None:
    server = await stack.server()
    await mark_server_ready(stack.settings.database_url, server["id"])
    project = await stack.project()
    staging = await stack.environment(project["id"], server["id"])
    prod = await stack.environment(
        project["id"], server["id"], name="production", kind="production"
    )
    build_id = await insert_build(stack.settings.database_url, stack.org_id, project["id"])
    deployer, _ = await stack.user("deployer")
    viewer, _ = await stack.user("viewer")

    # Everyone reads.
    for client in (deployer, viewer):
        assert (await client.get(f"/api/v1/servers/{server['id']}")).status_code == 200
        assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 200

    admin_only = [
        (
            "POST",
            "/api/v1/servers",
            {"org_id": stack.org_id, "name": "nope", "host": "203.0.113.20"},
        ),
        ("POST", f"/api/v1/servers/{server['id']}/setup", None),
        ("POST", f"/api/v1/servers/{server['id']}/install-command", None),
        ("DELETE", f"/api/v1/servers/{server['id']}", None),
        ("PUT", "/api/v1/github/connection", {"org_id": stack.org_id, "token": MOCK_TOKEN}),
        ("POST", "/api/v1/projects", {"org_id": stack.org_id, "name": "Nope"}),
        (
            "POST",
            f"/api/v1/projects/{project['id']}/environments",
            {"name": "qa", "kind": "staging", "server_id": server["id"]},
        ),
        (
            "POST",
            "/api/v1/confirmations",
            {"kind": "deploy", "environment_id": prod["id"], "build_id": build_id},
        ),
        ("PUT", f"/api/v1/environments/{prod['id']}/variables", {"key": "K", "value": "v"}),
        (
            "POST",
            "/api/v1/domains",
            {"environment_id": prod["id"], "hostname": "prod.example.test"},
        ),
        (
            "POST",
            f"/api/v1/orgs/{stack.org_id}/members",
            {"email": "x@example.test", "role": "admin", "name": "X", "password": "Some-Pass-123"},
        ),
        ("GET", f"/api/v1/audit?org_id={stack.org_id}", None),
    ]
    for client in (deployer, viewer):
        for method, path, body in admin_only:
            r = await client.request(method, path, json=body)
            assert r.status_code == 403, f"{method} {path}: {r.status_code} {r.text}"
            assert r.json()["error"]["code"] in ("insufficient_role",)

    # Deployers deploy staging, edit its variables and domains; viewers cannot.
    r = await deployer.post(
        "/api/v1/deployments", json={"environment_id": staging["id"], "build_id": build_id}
    )
    assert r.status_code == 202
    assert (
        await deployer.put(
            f"/api/v1/environments/{staging['id']}/variables", json={"key": "K", "value": "v"}
        )
    ).status_code == 200
    for method, path, body in (
        ("POST", "/api/v1/deployments", {"environment_id": staging["id"], "build_id": build_id}),
        ("PUT", f"/api/v1/environments/{staging['id']}/variables", {"key": "K", "value": "v"}),
        ("POST", "/api/v1/builds", {"project_id": project["id"]}),
    ):
        r = await viewer.request(method, path, json=body)
        assert r.status_code == 403, path
    await deployer.aclose()
    await viewer.aclose()


async def test_member_management_keeps_an_admin(stack: Stack) -> None:
    _, uid = await stack.user("viewer")
    members = await stack.ok("GET", f"/api/v1/orgs/{stack.org_id}/members")
    assert {m["role"] for m in members} == {"admin", "viewer"}
    await stack.ok("PATCH", f"/api/v1/orgs/{stack.org_id}/members/{uid}", {"role": "deployer"})
    me = await stack.ok("GET", "/api/v1/auth/me")
    assert (
        await stack.err(
            "PATCH",
            f"/api/v1/orgs/{stack.org_id}/members/{me['id']}",
            {"role": "viewer"},
            status=409,
        )
        == "last_admin"
    )
    assert (
        await stack.err("DELETE", f"/api/v1/orgs/{stack.org_id}/members/{me['id']}", status=409)
        == "last_admin"
    )
    await stack.ok("DELETE", f"/api/v1/orgs/{stack.org_id}/members/{uid}", status=204)
    assert (
        await stack.err(
            "POST",
            f"/api/v1/orgs/{stack.org_id}/members",
            {"email": "new@example.test"},
            status=404,
        )
        == "user_not_found"
    )
    await stack.ok(
        "POST",
        f"/api/v1/orgs/{stack.org_id}/members",
        {"email": "new@example.test", "name": "New", "password": "New-Pass-1234"},
        status=201,
    )
    assert (
        await stack.err(
            "POST",
            f"/api/v1/orgs/{stack.org_id}/members",
            {"email": "new@example.test"},
            status=409,
        )
        == "already_member"
    )


async def test_orgs_create_rename_and_list(stack: Stack) -> None:
    org = await stack.ok("POST", "/api/v1/orgs", {"name": "Initech"}, status=201)
    assert org["role"] == "admin" and org["slug"] == "initech"
    renamed = await stack.ok("PATCH", f"/api/v1/orgs/{org['id']}", {"name": "Initech Labs"})
    assert renamed["name"] == "Initech Labs"
    names = [o["name"] for o in await stack.ok("GET", "/api/v1/orgs")]
    assert names == ["Acme", "Initech Labs"]
