from __future__ import annotations

import uuid

import pytest

from deployone.core.config import Settings
from deployone.core.kv import MemoryKV
from deployone.core.net import as_ip, canonical_host, check_host, is_forbidden_ip
from deployone.core.schemas import decode_cursor, encode_cursor
from deployone.core.sealing import LocalSealer
from deployone.core.security import (
    constant_time_equals,
    decode_session,
    hash_password,
    issue_session,
    new_confirmation_token,
    new_prefixed_secret,
    password_problems,
    token_hash,
    verify_password,
)
from deployone.core.text import first_line, slugify


def test_production_guard_lists_every_unsafe_option() -> None:
    s = Settings(
        environment="production",
        storage="local",
        registry_insecure=True,
        builder_tls=False,
        agent_gateway_url="http://gw",
    )
    problems = " ".join(s.problems())
    for needle in (
        "SESSION_SECRET",
        "COOKIE_SECURE",
        "STORAGE",
        "AGENT_GATEWAY_URL",
        "BUILDER_TLS",
        "REGISTRY_INSECURE",
        "PUBLIC_URL",
    ):
        assert needle in problems
    with pytest.raises(RuntimeError, match="unsafe production configuration"):
        s.guard()


def test_safe_production_settings_boot() -> None:
    s = Settings(
        environment="production",
        session_secret="a" * 40,
        local_master_key="b" * 40,
        cookie_secure=True,
        storage="s3",
        public_url="https://deploy.example.com",
        agent_gateway_url="https://agents.example.com",
        cors_origins="https://deploy.example.com",
    )
    assert s.problems() == []
    s.guard()
    assert s.cors_origins == ["https://deploy.example.com"]
    assert s.webhook_url == "https://deploy.example.com/api/v1/webhooks/github"
    Settings(environment="development").guard()


def test_demo_private_key_accepts_base64() -> None:
    import base64

    key = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nabc\n"  # a shape, not a key
    assert (
        Settings(
            DEPLOYONE_DEMO_SSH_PRIVATE_KEY=base64.b64encode(key.encode()).decode()
        ).demo_private_key.strip()
        == key.strip()
    )
    assert Settings(DEPLOYONE_DEMO_SSH_PRIVATE_KEY=key).demo_private_key == key.strip()


async def test_local_sealer_binds_the_context() -> None:
    sealer = LocalSealer("test-only-master-key-with-32-plus-bytes-ok")
    sealed = await sealer.seal("s3cret-value", "env_var:1")
    assert b"s3cret" not in sealed
    assert await sealer.open(sealed, "env_var:1") == "s3cret-value"
    with pytest.raises(Exception):
        await sealer.open(sealed, "env_var:2")
    with pytest.raises(ValueError):
        await sealer.open(b"\x02" + sealed[1:], "env_var:1")


def test_passwords_sessions_and_tokens() -> None:
    h = hash_password("Good-Pass-123")
    assert (
        verify_password("Good-Pass-123", h)
        and not verify_password("nope", h)
        and not verify_password("x", None)
    )
    assert password_problems("short") == [
        "at least 10 characters",
        "upper and lower case letters",
        "a digit",
    ]
    uid = uuid.uuid4()
    token = issue_session(uid, "user", 3, "k" * 40, 1)
    claims = decode_session(token, "k" * 40)
    assert claims is not None and claims.user_id == uid and claims.session_version == 3
    assert (
        decode_session(token, "other" * 10) is None and decode_session("garbage", "k" * 40) is None
    )
    t, hashed = new_confirmation_token()
    assert token_hash(t) == hashed and constant_time_equals(hashed, token_hash(t))
    secret, sh = new_prefixed_secret("d1a_")
    assert secret.startswith("d1a_") and token_hash(secret) == sh


async def test_memory_kv_expiry_eviction_and_limits() -> None:
    kv = MemoryKV(max_entries=2, max_bytes=1_000)
    await kv.set("a", b"1", 60)
    await kv.set("b", b"2", 60)
    await kv.set("c", b"3", 60)
    assert await kv.get("a") is None and await kv.get("c") == b"3"
    await kv.set("big", b"x" * 2_000, 60)
    assert await kv.get("big") is None
    await kv.delete("c")
    assert await kv.get("c") is None
    assert (await kv.hit("rl", 2)).allowed and (await kv.hit("rl", 2)).allowed
    assert not (await kv.hit("rl", 2)).allowed
    await kv.ping()
    await kv.close()


@pytest.mark.parametrize(
    ("host", "ok"),
    [
        ("203.0.113.5", True),
        ("edge-1.example.com", True),
        ("10.0.0.1", True),
        ("169.254.169.254", False),
        ("0xa9fea9fe", False),
        ("metadata", False),
        ("a b", False),
        ("http://x", False),
        ("::ffff:169.254.169.254", False),
    ],
)
def test_check_host(host: str, ok: bool) -> None:
    if ok:
        assert check_host(host)
    else:
        with pytest.raises(ValueError):
            check_host(host)


def test_net_helpers_and_text() -> None:
    assert canonical_host("Example.COM.") == "example.com"
    ip = as_ip("2852039166")
    assert ip is not None and is_forbidden_ip(ip)
    assert as_ip("example.com") is None
    assert slugify("Northwind Storefront!") == "northwind-storefront" and slugify("!!!", "x") == "x"
    assert first_line("\n  hello\nworld") == "hello"
    assert (
        decode_cursor(encode_cursor("2026|abc")) == "2026|abc"
        and not decode_cursor("%%%")
        and decode_cursor(None) is None
    )
