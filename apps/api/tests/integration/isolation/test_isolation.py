"""A10: organizations, projects and servers are isolated structurally. A person outside an
organization gets 404 for every one of its resources (its existence does not leak) and
never sees its rows in a list, whatever id they guess."""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.conftest import PASSWORD, Stack, login
from tests.integration.helpers import insert_build, mark_server_ready

pytestmark = pytest.mark.integration


async def outsider(stack: Stack) -> tuple[Any, str]:
    """A person with an organization of their own, and nothing in Acme."""
    email = "outsider@example.test"
    other_org = await stack.ok("POST", "/api/v1/orgs", {"name": "Globex"}, status=201)
    await stack.ok(
        "POST",
        f"/api/v1/orgs/{other_org['id']}/members",
        {"email": email, "role": "admin", "name": "Out Sider", "password": PASSWORD},
        status=201,
    )
    client = await login(stack.api_url, {"email": email, "password": PASSWORD})
    return client, other_org["id"]


async def test_every_resource_of_another_organization_is_404(stack: Stack) -> None:
    server = await stack.server()
    await mark_server_ready(stack.settings.database_url, server["id"])
    project = await stack.project()
    staging = await stack.environment(project["id"], server["id"])
    prod = await stack.environment(
        project["id"], server["id"], name="production", kind="production"
    )
    build_id = await insert_build(stack.settings.database_url, stack.org_id, project["id"])
    conf = await stack.ok(
        "POST",
        "/api/v1/confirmations",
        {"kind": "deploy", "environment_id": prod["id"], "build_id": build_id},
        status=201,
    )
    dep = await stack.ok(
        "POST",
        "/api/v1/deployments",
        {"environment_id": staging["id"], "build_id": build_id},
        status=202,
    )
    domain = await stack.ok(
        "POST",
        "/api/v1/domains",
        {"environment_id": staging["id"], "hostname": "iso.example.test"},
        status=201,
    )

    client, other_org = await outsider(stack)
    gets = [
        f"/api/v1/orgs/{stack.org_id}",
        f"/api/v1/orgs/{stack.org_id}/members",
        f"/api/v1/servers/{server['id']}",
        f"/api/v1/servers/{server['id']}/health",
        f"/api/v1/servers/{server['id']}/setup-log",
        f"/api/v1/projects/{project['id']}",
        f"/api/v1/environments/{staging['id']}",
        f"/api/v1/environments/{staging['id']}/variables",
        f"/api/v1/builds/{build_id}",
        f"/api/v1/deployments/{dep['id']}",
        f"/api/v1/deployments/{dep['id']}/logs/history",
        f"/api/v1/confirmations/{conf['id']}",
        f"/api/v1/servers?org_id={stack.org_id}",
        f"/api/v1/projects?org_id={stack.org_id}",
        f"/api/v1/deployments?org_id={stack.org_id}",
        f"/api/v1/builds?org_id={stack.org_id}",
        f"/api/v1/domains?org_id={stack.org_id}",
        f"/api/v1/confirmations?org_id={stack.org_id}",
        f"/api/v1/overview?org_id={stack.org_id}",
        f"/api/v1/audit?org_id={stack.org_id}",
        f"/api/v1/github/connection?org_id={stack.org_id}",
    ]
    for path in gets:
        r = await client.get(path)
        assert r.status_code == 404, f"{path}: {r.status_code} {r.text}"
    writes = [
        ("POST", f"/api/v1/servers/{server['id']}/setup", None),
        ("DELETE", f"/api/v1/servers/{server['id']}", None),
        (
            "POST",
            f"/api/v1/projects/{project['id']}/environments",
            {"name": "qa", "kind": "staging", "server_id": server["id"]},
        ),
        ("PUT", f"/api/v1/environments/{staging['id']}/variables", {"key": "X", "value": "y"}),
        ("POST", "/api/v1/deployments", {"environment_id": staging["id"]}),
        ("POST", f"/api/v1/deployments/{dep['id']}/rollback", None),
        (
            "POST",
            f"/api/v1/confirmations/{conf['id']}/begin",
            {"confirm_token": conf["confirm_token"], "digest": conf["digest"]},
        ),
        ("POST", f"/api/v1/confirmations/{conf['id']}/cancel", None),
        ("DELETE", f"/api/v1/domains/{domain['id']}", None),
        (
            "POST",
            "/api/v1/domains",
            {"environment_id": staging["id"], "hostname": "steal.example.test"},
        ),
    ]
    for method, path, body in writes:
        r = await client.request(method, path, json=body)
        assert r.status_code == 404, f"{method} {path}: {r.status_code} {r.text}"
    # The outsider's own organization lists none of Acme's rows.
    for path in ("servers", "projects", "deployments", "builds", "domains"):
        rows = (await client.get(f"/api/v1/{path}", params={"org_id": other_org})).json()
        items = rows["items"] if isinstance(rows, dict) else rows
        assert items == [], path
    # Creating in Acme by naming its id in a body is refused too.
    r = await client.post(
        "/api/v1/servers", json={"org_id": stack.org_id, "name": "x", "host": "203.0.113.5"}
    )
    assert r.status_code == 404
    r = await client.post("/api/v1/projects", json={"org_id": stack.org_id, "name": "x"})
    assert r.status_code == 404
    # A server of another organization cannot be named as an environment's target.
    their_server = (
        await client.post(
            "/api/v1/servers", json={"org_id": other_org, "name": "theirs", "host": "203.0.113.9"}
        )
    ).json()
    r = await stack.client.post(
        f"/api/v1/projects/{project['id']}/environments",
        json={"name": "x", "kind": "staging", "server_id": their_server["id"]},
    )
    assert r.status_code == 404
    await client.aclose()


async def test_scoped_repository_refuses_a_row_of_another_organization(stack: Stack) -> None:
    import uuid

    from deployone.core.db import Database
    from deployone.core.scope import CrossTenantWriteError, OrgScope
    from deployone.projects.models import Project
    from deployone.projects.service import ProjectRepository

    db = Database(stack.settings.database_url, pool_size=1, max_overflow=0)
    try:
        async with db.sessionmaker() as session:
            repo = ProjectRepository(session, OrgScope(uuid.UUID(stack.org_id)))
            with pytest.raises(CrossTenantWriteError):
                repo.add(Project(org_id=uuid.uuid4(), name="x", slug="x"))
            other = await repo.get(uuid.uuid4())
            assert other is None
    finally:
        await db.dispose()
