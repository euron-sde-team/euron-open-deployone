"""A3: a production release needs a second, explicit confirmation from the person who
requested it (a one-time token plus the digest of exactly what will run), and there is no
override path anywhere. Every way around the gate is tried here and must be refused."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from tests.integration.conftest import Stack
from tests.integration.helpers import insert_build, mark_server_ready, sql

pytestmark = pytest.mark.integration


async def production(stack: Stack) -> dict[str, Any]:
    server = await stack.server()
    await mark_server_ready(stack.settings.database_url, server["id"])
    project = await stack.project()
    staging = await stack.environment(project["id"], server["id"], auto_deploy=True)
    prod = await stack.environment(
        project["id"], server["id"], name="production", kind="production"
    )
    build_id = await insert_build(stack.settings.database_url, stack.org_id, project["id"])
    return {
        "server": server,
        "project": project,
        "staging": staging,
        "prod": prod,
        "build_id": build_id,
    }


async def prepare(
    stack: Stack, env: dict[str, Any], build_id: str, client: Any = None
) -> dict[str, Any]:
    body = {"kind": "deploy", "environment_id": env["prod"]["id"], "build_id": build_id}
    return dict(await stack.ok("POST", "/api/v1/confirmations", body, status=201, client=client))


async def begin(
    stack: Stack,
    c: dict[str, Any],
    *,
    token: str | None = None,
    digest: str | None = None,
    client: Any = None,
    status: int = 200,
) -> Any:
    body = {"confirm_token": token or c["confirm_token"], "digest": digest or c["digest"]}
    return await stack.ok(
        "POST", f"/api/v1/confirmations/{c['id']}/begin", body, status=status, client=client
    )


async def production_deployments(stack: Stack, env: dict[str, Any]) -> list[Any]:
    return await sql(
        stack.settings.database_url,
        "SELECT id, status, confirmation_id FROM deployments WHERE environment_id = :e",
        e=env["prod"]["id"],
    )


async def test_direct_production_deploy_is_refused(stack: Stack) -> None:
    env = await production(stack)
    code = await stack.err(
        "POST", "/api/v1/deployments", {"environment_id": env["prod"]["id"]}, status=409
    )
    assert code == "confirmation_required"
    code = await stack.err(
        "POST",
        "/api/v1/deployments",
        {"environment_id": env["prod"]["id"], "build_id": env["build_id"]},
        status=409,
    )
    assert code == "confirmation_required"
    assert await production_deployments(stack, env) == []


@pytest.mark.parametrize("field", ["force", "skip_confirmation", "override", "confirmed"])
async def test_no_override_field_exists(stack: Stack, field: str) -> None:
    env = await production(stack)
    body = {"environment_id": env["prod"]["id"], field: True}
    code = await stack.err("POST", "/api/v1/deployments", body, status=422)
    assert code == "validation_error"
    c = await prepare(stack, env, env["build_id"])
    code = await stack.err(
        "POST",
        f"/api/v1/confirmations/{c['id']}/begin",
        {"confirm_token": c["confirm_token"], "digest": c["digest"], field: True},
        status=422,
    )
    assert code == "validation_error"
    assert await production_deployments(stack, env) == []


async def test_prepare_describes_exactly_what_runs_and_runs_nothing(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    assert c["status"] == "pending" and c["yours"] is True
    assert len(c["digest"]) == 64 and c["confirm_token"]
    payload = c["payload"]
    assert payload["environment"]["kind"] == "production"
    assert payload["server"]["id"] == env["server"]["id"]
    assert payload["image"]["digest"].startswith("sha256:")
    assert payload["image"]["tag"] == "b1"
    assert await production_deployments(stack, env) == []
    actions = [e["action"] for e in await stack.audit(action="deploy.")]
    assert actions == ["deploy.requested"]
    # The token is shown once: reading it back never returns it.
    again = await stack.ok("GET", f"/api/v1/confirmations/{c['id']}")
    assert "confirm_token" not in again


async def test_confirmed_by_its_author_creates_exactly_one_bound_deployment(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    out = await begin(stack, c)
    assert out["status"] == "executing" and out["deployment_id"]
    rows = await production_deployments(stack, env)
    assert len(rows) == 1 and str(rows[0][2]) == c["id"]
    actions = [e["action"] for e in await stack.audit(action="deploy.")]
    assert "deploy.confirmed" in actions
    # The token is one-time.
    assert (
        await stack.ok(
            "POST",
            f"/api/v1/confirmations/{c['id']}/begin",
            {"confirm_token": c["confirm_token"], "digest": c["digest"]},
            status=409,
        )
    )["error"]["code"] == "confirmation_used"


async def test_wrong_token_and_wrong_digest_are_refused(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    assert (await begin(stack, c, token="not-the-token-at-all", status=403))["error"][
        "code"
    ] == "token_mismatch"
    assert (await begin(stack, c, digest="0" * 64, status=409))["error"][
        "code"
    ] == "digest_mismatch"
    assert await production_deployments(stack, env) == []
    rejected = [
        e["details"]["reason"] for e in await stack.audit(action="deploy.confirmation_rejected")
    ]
    assert sorted(rejected) == ["digest_mismatch", "wrong_token"]
    # Still pending: the right person with the right token and digest can still confirm.
    assert (await begin(stack, c))["status"] == "executing"


async def test_another_admin_cannot_confirm_someone_elses_release(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    other, _ = await stack.user("admin")
    out = await begin(stack, c, client=other, status=403)
    assert out["error"]["code"] == "not_your_confirmation"
    assert await production_deployments(stack, env) == []
    await other.aclose()


async def test_instance_administrator_gets_no_bypass(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    await sql(stack.settings.database_url, "UPDATE users SET role = 'admin'")
    other, _ = await stack.user("admin")
    await sql(stack.settings.database_url, "UPDATE users SET role = 'admin'")
    assert (await begin(stack, c, client=other, status=403))["error"][
        "code"
    ] == "not_your_confirmation"
    code = await stack.err(
        "POST",
        "/api/v1/deployments",
        {"environment_id": env["prod"]["id"]},
        status=409,
        client=other,
    )
    assert code == "confirmation_required"
    await other.aclose()


async def test_deployers_and_viewers_cannot_prepare_production(stack: Stack) -> None:
    env = await production(stack)
    for role in ("deployer", "viewer"):
        client, _ = await stack.user(role)
        body = {"kind": "deploy", "environment_id": env["prod"]["id"], "build_id": env["build_id"]}
        assert (
            await stack.err("POST", "/api/v1/confirmations", body, status=403, client=client)
            == "insufficient_role"
        )
        await client.aclose()


async def test_demoted_author_can_no_longer_confirm(stack: Stack) -> None:
    env = await production(stack)
    admin2, admin2_id = await stack.user("admin")
    c = await prepare(stack, env, env["build_id"], client=admin2)
    await stack.ok(
        "PATCH", f"/api/v1/orgs/{stack.org_id}/members/{admin2_id}", {"role": "deployer"}
    )
    assert (await begin(stack, c, client=admin2, status=403))["error"][
        "code"
    ] == "insufficient_role"
    assert await production_deployments(stack, env) == []
    await admin2.aclose()


async def test_expired_confirmation_is_refused(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    await sql(
        stack.settings.database_url,
        "UPDATE confirmations SET expires_at = now() - interval '1 second' WHERE id = :id",
        id=c["id"],
    )
    assert (await begin(stack, c, status=410))["error"]["code"] == "confirmation_expired"
    assert await production_deployments(stack, env) == []


@pytest.mark.parametrize("change", ["secret", "server", "domain", "live_release"])
async def test_a_change_after_preparing_invalidates_the_confirmation(
    stack: Stack, change: str
) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    if change == "secret":
        await stack.ok(
            "PUT",
            f"/api/v1/environments/{env['prod']['id']}/variables",
            {"key": "API_KEY", "value": "rotated-value-123", "is_secret": True},
        )
    elif change == "server":
        other = await stack.server()
        await stack.ok(
            "PATCH", f"/api/v1/environments/{env['prod']['id']}", {"server_id": other["id"]}
        )
    elif change == "domain":
        await stack.ok(
            "POST",
            "/api/v1/domains",
            {"environment_id": env["prod"]["id"], "hostname": "shop.example.test"},
            status=201,
        )
    else:
        # Another release went live in between: what this one would replace changed.
        other_build = await insert_build(
            stack.settings.database_url, stack.org_id, env["project"]["id"], 2
        )
        first = await prepare(stack, env, other_build)
        await begin(stack, first)
        dep = (await production_deployments(stack, env))[0][0]
        await sql(
            stack.settings.database_url,
            "UPDATE deployments SET status = 'live', live_at = now() WHERE id = :d",
            d=dep,
        )
        await sql(
            stack.settings.database_url,
            "UPDATE environments SET current_deployment_id = :d WHERE id = :e",
            d=dep,
            e=env["prod"]["id"],
        )
    before = len(await production_deployments(stack, env))
    assert (await begin(stack, c, status=409))["error"]["code"] == "release_changed"
    assert len(await production_deployments(stack, env)) == before


async def test_double_submit_creates_one_deployment(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    body = {"confirm_token": c["confirm_token"], "digest": c["digest"]}
    results = await asyncio.gather(
        *[stack.client.post(f"/api/v1/confirmations/{c['id']}/begin", json=body) for _ in range(6)]
    )
    assert sorted(r.status_code for r in results) == [200] + [409] * 5
    assert len(await production_deployments(stack, env)) == 1


async def test_production_rollback_needs_a_confirmation_too(stack: Stack) -> None:
    env = await production(stack)
    dep_id = str(uuid.uuid4())
    await sql(
        stack.settings.database_url,
        "INSERT INTO deployments (id, org_id, project_id, environment_id, server_id, build_id, number, kind, status, trigger, "
        "triggered_by_label, created_at, live_at, finished_at) VALUES (:id, :o, :p, :e, :s, :b, 1, 'deploy', 'superseded', "
        "'manual', 'x', now(), now(), now())",
        id=dep_id,
        o=stack.org_id,
        p=env["project"]["id"],
        e=env["prod"]["id"],
        s=env["server"]["id"],
        b=env["build_id"],
    )
    code = await stack.err("POST", f"/api/v1/deployments/{dep_id}/rollback", status=409)
    assert code == "confirmation_required"
    c = await stack.ok(
        "POST",
        "/api/v1/confirmations",
        {"kind": "rollback", "environment_id": env["prod"]["id"], "deployment_id": dep_id},
        status=201,
    )
    assert c["payload"]["restores"]["deployment_id"] == dep_id
    out = await begin(stack, c)
    assert out["status"] == "executing"


async def test_production_cannot_auto_deploy_even_in_the_database(stack: Stack) -> None:
    env = await production(stack)
    code = await stack.err(
        "PATCH", f"/api/v1/environments/{env['prod']['id']}", {"auto_deploy": True}, status=422
    )
    assert code == "production_auto_deploy_refused"
    with pytest.raises(Exception, match="ck_environments_no_auto_deploy_to_production"):
        await sql(
            stack.settings.database_url,
            "UPDATE environments SET auto_deploy = true WHERE id = :e",
            e=env["prod"]["id"],
        )


async def test_worker_refuses_a_production_deployment_without_an_executing_confirmation(
    stack: Stack,
) -> None:
    """Defence in depth: a production deployment row that reached the queue by any other
    route (a bug, a hand-written INSERT) is refused by the worker before any server
    operation is queued."""
    from deployone.core.container import Container
    from deployone.deployments import release

    env = await production(stack)
    dep_id = str(uuid.uuid4())
    await sql(
        stack.settings.database_url,
        "INSERT INTO deployments (id, org_id, project_id, environment_id, server_id, build_id, number, kind, status, trigger, "
        "triggered_by_label, created_at) VALUES (:id, :o, :p, :e, :s, :b, 7, 'deploy', 'building', 'manual', 'x', now())",
        id=dep_id,
        o=stack.org_id,
        p=env["project"]["id"],
        e=env["prod"]["id"],
        s=env["server"]["id"],
        b=env["build_id"],
    )
    c = Container.build(stack.settings)
    try:
        outcome = await release.process(c, uuid.UUID(dep_id), "test")
    finally:
        await c.close()
    assert outcome == "refused"
    jobs = await sql(
        stack.settings.database_url,
        "SELECT count(*) FROM agent_jobs WHERE deployment_id = :d",
        d=dep_id,
    )
    assert jobs[0][0] == 0
    assert "deployment.refused" in [e["action"] for e in await stack.audit(action="deployment.")]


async def test_cancel_and_listing(stack: Stack) -> None:
    env = await production(stack)
    c = await prepare(stack, env, env["build_id"])
    listed = await stack.ok(
        "GET", "/api/v1/confirmations", params={"org_id": stack.org_id, "status": "pending"}
    )
    assert [x["id"] for x in listed["items"]] == [c["id"]]
    out = await stack.ok("POST", f"/api/v1/confirmations/{c['id']}/cancel")
    assert out["status"] == "cancelled"
    assert (await begin(stack, c, status=409))["error"]["code"] == "confirmation_used"


async def test_not_production_and_bad_requests(stack: Stack) -> None:
    env = await production(stack)
    code = await stack.err(
        "POST",
        "/api/v1/confirmations",
        {"kind": "deploy", "environment_id": env["staging"]["id"], "build_id": env["build_id"]},
        status=422,
    )
    assert code == "not_production"
    code = await stack.err(
        "POST",
        "/api/v1/confirmations",
        {"kind": "deploy", "environment_id": env["prod"]["id"]},
        status=422,
    )
    assert code == "build_required"
    code = await stack.err(
        "POST",
        "/api/v1/confirmations",
        {"kind": "rollback", "environment_id": env["prod"]["id"]},
        status=422,
    )
    assert code == "deployment_required"
