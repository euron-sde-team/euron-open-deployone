from __future__ import annotations

import pytest

from tests.integration.conftest import Stack
from tests.integration.helpers import insert_build, mark_server_ready, sql

pytestmark = pytest.mark.integration


async def test_projects_environments_and_generated_hostnames(stack: Stack) -> None:
    server = await stack.server(base_domain="apps.example.test")
    project = await stack.project("Online Shop")
    assert (
        project["slug"] == "online-shop"
        and project["environments"] == []
        and project["repository"] is None
    )
    staging = await stack.environment(project["id"], server["id"])
    assert staging["hostname"] == "staging-online-shop.apps.example.test"
    assert staging["urls"] == ["https://staging-online-shop.apps.example.test"]
    assert (
        await stack.err(
            "POST",
            f"/api/v1/projects/{project['id']}/environments",
            {"name": "staging", "kind": "staging", "server_id": server["id"]},
            status=409,
        )
        == "environment_name_taken"
    )
    code = await stack.err(
        "POST",
        f"/api/v1/projects/{project['id']}/environments",
        {
            "name": "production",
            "kind": "production",
            "server_id": server["id"],
            "auto_deploy": True,
        },
        status=422,
    )
    assert code == "production_auto_deploy_refused"
    out = await stack.ok(
        "PATCH",
        f"/api/v1/environments/{staging['id']}",
        {"branch": "develop", "health_path": "/up", "container_port": 3000},
    )
    assert (out["branch"], out["health_path"], out["container_port"]) == ("develop", "/up", 3000)
    second = await stack.project("Online Shop")
    assert second["slug"] == "online-shop-2"
    renamed = await stack.ok(
        "PATCH", f"/api/v1/projects/{second['id']}", {"name": "Back office", "description": "Admin"}
    )
    assert renamed["name"] == "Back office"
    listed = await stack.ok("GET", "/api/v1/projects", params={"org_id": stack.org_id})
    assert [p["name"] for p in listed] == ["Back office", "Online Shop"]
    await stack.ok("DELETE", f"/api/v1/environments/{staging['id']}", status=204)
    await stack.ok("DELETE", f"/api/v1/projects/{second['id']}", status=204)


async def test_a8_variables_are_sealed_and_secrets_never_returned(stack: Stack) -> None:
    server = await stack.server()
    project = await stack.project()
    env = await stack.environment(project["id"], server["id"])
    await stack.ok(
        "PUT",
        f"/api/v1/environments/{env['id']}/variables",
        {"key": "DATABASE_URL", "value": "postgres://app@db/app"},
    )
    out = await stack.ok(
        "PUT",
        f"/api/v1/environments/{env['id']}/variables",
        {"key": "STRIPE_KEY", "value": "sk_test_super_secret_value", "is_secret": True},
    )
    by_key = {v["key"]: v for v in out}
    assert by_key["DATABASE_URL"]["value"] == "postgres://app@db/app"
    assert by_key["STRIPE_KEY"]["value"] is None and by_key["STRIPE_KEY"]["is_secret"]
    raw = await sql(
        stack.settings.database_url, "SELECT key, value_sealed FROM environment_variables"
    )
    for _, sealed in raw:
        assert b"postgres://app" not in bytes(sealed) and b"sk_test_super" not in bytes(sealed)
    assert (
        await stack.err(
            "PUT",
            f"/api/v1/environments/{env['id']}/variables",
            {"key": "PIN", "value": "1234", "is_secret": True},
            status=422,
        )
        == "secret_too_short"
    )
    assert (
        await stack.err(
            "PUT",
            f"/api/v1/environments/{env['id']}/variables",
            {"key": "1BAD", "value": "x"},
            status=422,
        )
        == "validation_error"
    )
    # A secret is never a build argument, even when asked.
    out = await stack.ok(
        "PUT",
        f"/api/v1/environments/{env['id']}/variables",
        {
            "key": "STRIPE_KEY",
            "value": "sk_test_super_secret_value",
            "is_secret": True,
            "build_time": True,
        },
    )
    assert {v["key"]: v for v in out}["STRIPE_KEY"]["build_time"] is False
    out = await stack.ok("DELETE", f"/api/v1/environments/{env['id']}/variables/DATABASE_URL")
    assert [v["key"] for v in out] == ["STRIPE_KEY"]
    assert (
        await stack.err("DELETE", f"/api/v1/environments/{env['id']}/variables/NOPE", status=404)
        == "not_found"
    )
    actions = [e["action"] for e in await stack.audit(action="variable.")]
    assert actions.count("variable.created") == 2
    assert all("sk_test_super" not in str(e["details"]) for e in await stack.audit())


async def test_deployments_request_list_and_rollback_rules(stack: Stack) -> None:
    server = await stack.server()
    await mark_server_ready(stack.settings.database_url, server["id"])
    project = await stack.project()
    env = await stack.environment(project["id"], server["id"])
    build_id = await insert_build(stack.settings.database_url, stack.org_id, project["id"])
    d = await stack.ok(
        "POST",
        "/api/v1/deployments",
        {"environment_id": env["id"], "build_id": build_id},
        status=202,
    )
    assert d["status"] == "queued" and d["number"] == 1 and d["environment_name"] == "staging"
    built = await stack.ok(
        "POST", "/api/v1/deployments", {"environment_id": env["id"], "ref": "main"}, status=202
    )
    assert built["build"]["status"] == "queued" and built["build"]["number"] == 2
    page = await stack.ok("GET", "/api/v1/deployments", params={"org_id": stack.org_id, "limit": 1})
    assert len(page["items"]) == 1 and page["next_cursor"]
    rest = await stack.ok(
        "GET", "/api/v1/deployments", params={"org_id": stack.org_id, "cursor": page["next_cursor"]}
    )
    assert {page["items"][0]["id"], rest["items"][0]["id"]} == {d["id"], built["id"]}
    assert (
        await stack.err("POST", f"/api/v1/deployments/{d['id']}/rollback", status=422)
        == "not_a_previous_release"
    )
    other_build = await insert_build(
        stack.settings.database_url, stack.org_id, (await stack.project("Other"))["id"], 1
    )
    assert (
        await stack.err(
            "POST",
            "/api/v1/deployments",
            {"environment_id": env["id"], "build_id": other_build},
            status=422,
        )
        == "build_not_releasable"
    )
    builds = await stack.ok(
        "GET", "/api/v1/builds", params={"org_id": stack.org_id, "project_id": project["id"]}
    )
    assert [b["number"] for b in builds] == [2, 1]
    standalone = await stack.ok(
        "POST",
        "/api/v1/builds",
        {"project_id": project["id"], "environment_id": env["id"]},
        status=202,
    )
    assert standalone["status"] == "queued" and standalone["branch"] == "main"
    assert (await stack.ok("GET", f"/api/v1/builds/{standalone['id']}"))["number"] == 3
    overview = await stack.ok("GET", "/api/v1/overview", params={"org_id": stack.org_id})
    assert (
        overview["counts"]["projects"] == 2
        and overview["counts"]["deployments_7d"] == 2
        and len(overview["series"]) == 14
    )


async def test_domains_attach_and_detach(stack: Stack) -> None:
    server = await stack.server()
    project = await stack.project()
    env = await stack.environment(project["id"], server["id"])
    d = await stack.ok(
        "POST",
        "/api/v1/domains",
        {"environment_id": env["id"], "hostname": "Shop.Example.Test."},
        status=201,
    )
    assert d["hostname"] == "shop.example.test" and d["status"] == "pending"
    assert (
        await stack.err(
            "POST",
            "/api/v1/domains",
            {"environment_id": env["id"], "hostname": "shop.example.test"},
            status=409,
        )
        == "domain_taken"
    )
    assert (
        await stack.err(
            "POST",
            "/api/v1/domains",
            {"environment_id": env["id"], "hostname": "not a host"},
            status=422,
        )
        == "invalid_hostname"
    )
    listed = await stack.ok("GET", "/api/v1/domains", params={"org_id": stack.org_id})
    assert [x["hostname"] for x in listed] == ["shop.example.test"]
    await stack.ok("DELETE", f"/api/v1/domains/{d['id']}", status=204)
    assert await stack.ok("GET", "/api/v1/domains", params={"org_id": stack.org_id}) == []
