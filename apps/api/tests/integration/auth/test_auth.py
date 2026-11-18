from __future__ import annotations

import asyncio

import httpx
import pytest

from tests.integration.conftest import ADMIN, Stack, login

pytestmark = pytest.mark.integration


async def test_login_session_me_and_logout_revokes(stack: Stack) -> None:
    me = await stack.ok("GET", "/api/v1/auth/me")
    assert me["email"] == ADMIN["email"]
    session = await stack.ok("GET", "/api/v1/auth/session")
    assert session["user"]["id"] == me["id"]
    await stack.ok("POST", "/api/v1/auth/logout")
    assert (await stack.client.get("/api/v1/auth/me")).status_code == 401
    anon = await stack.ok(
        "GET", "/api/v1/auth/session", client=httpx.AsyncClient(base_url=stack.api_url)
    )
    assert anon["user"] is None


async def test_wrong_password_and_lockout(stack: Stack) -> None:
    async with httpx.AsyncClient(base_url=stack.api_url) as c:
        for _ in range(5):
            r = await c.post(
                "/api/v1/auth/login", json={"email": ADMIN["email"], "password": "Wrong-Pass-1"}
            )
            assert r.status_code == 401
        r = await c.post("/api/v1/auth/login", json=ADMIN)
        assert r.status_code == 401 and r.json()["error"]["code"] == "account_locked"
        r = await c.post(
            "/api/v1/auth/login", json={"email": "nobody@example.test", "password": "Whatever-1"}
        )
        assert r.json()["error"]["code"] == "invalid_credentials"


async def test_cookie_changes_need_the_csrf_header(stack: Stack) -> None:
    async with httpx.AsyncClient(base_url=stack.api_url) as c:
        r = await c.post("/api/v1/auth/login", json=ADMIN)
        assert "d1_session" in r.cookies
        r = await c.post("/api/v1/orgs", json={"name": "Via cookie"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_required"
        r = await c.post("/api/v1/orgs", json={"name": "Via cookie"}, headers={"x-d1-csrf": "1"})
        assert r.status_code == 201
        assert (await c.get("/api/v1/orgs")).status_code == 200


async def test_password_change_ends_other_sessions(stack: Stack) -> None:
    other = await login(stack.api_url)
    out = await stack.ok(
        "POST",
        "/api/v1/auth/password",
        {"current_password": ADMIN["password"], "new_password": "Brand-New-Pass-9"},
    )
    assert out["session_token"]
    assert (await other.get("/api/v1/auth/me")).status_code == 401
    weak = await stack.client.post(
        "/api/v1/auth/password",
        json={"current_password": "Brand-New-Pass-9", "new_password": "alllowercase"},
        headers={"authorization": f"Bearer {out['session_token']}"},
    )
    assert weak.json()["error"]["code"] == "weak_password"
    await other.aclose()


async def test_unauthenticated_requests_are_refused(stack: Stack) -> None:
    async with httpx.AsyncClient(base_url=stack.api_url) as c:
        for path in (
            "/api/v1/orgs",
            f"/api/v1/servers?org_id={stack.org_id}",
            f"/api/v1/projects?org_id={stack.org_id}",
        ):
            r = await c.get(path)
            assert r.status_code == 401 and r.json()["error"]["code"] == "not_signed_in"
        r = await c.get("/api/v1/orgs", headers={"authorization": "Bearer forged.token.value"})
        assert r.json()["error"]["code"] == "session_expired"


async def test_login_rate_limit(stack: Stack) -> None:
    stack.settings.login_rpm_per_ip = 3
    async with httpx.AsyncClient(base_url=stack.api_url) as c:
        codes = [
            (
                await c.post(
                    "/api/v1/auth/login", json={"email": "x@example.test", "password": "Nope-12345"}
                )
            ).status_code
            for _ in range(5)
        ]
    assert 429 in codes
    await asyncio.sleep(0)
