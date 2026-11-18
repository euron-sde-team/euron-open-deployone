"""The control plane's operation list and the agent's are the same list, and every
operation's parameters are validated narrowly before anything is queued."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from deployone.agents.models import OPS
from deployone.agents.schemas import PARAMS
from deployone.agents.service import _deep_merge, validate

GO_OPS = Path(__file__).resolve().parents[4] / "agent/internal/ops/ops.go"


def test_python_and_go_allowlists_match() -> None:
    source = GO_OPS.read_text()
    block = source.split("var Allowed = []string{", 1)[1].split("}", 1)[0]
    assert tuple(re.findall(r'"([a-z.]+)"', block)) == OPS
    assert set(PARAMS) == set(OPS)


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("shell.exec", {"cmd": "id"}),
        (
            "container.run",
            {"name": "web", "image": "r/x:y", "deployment_id": "d", "container_port": 80},
        ),
        (
            "container.run",
            {"name": "d1-web", "image": "R/X", "deployment_id": "d", "container_port": 80},
        ),
        (
            "container.run",
            {
                "name": "d1-web",
                "image": "r/x:y",
                "deployment_id": "d",
                "container_port": 80,
                "privileged": True,
            },
        ),
        (
            "container.run",
            {"name": "d1-web", "image": "r/x:y", "deployment_id": "d", "container_port": 70000},
        ),
        ("container.health", {"name": "d1-web", "host_port": 1, "path": "no-slash"}),
        ("proxy.route", {"route_id": "../x", "hosts": ["a.test"], "upstream_port": 1, "proxy": {}}),
        ("proxy.probe", {"host": "a b"}),
        ("tls.probe", {"host": "a.test", "port": 22}),
        ("docker.info", {"anything": 1}),
    ],
)
def test_invalid_operations_are_refused(op: str, params: dict[str, object]) -> None:
    with pytest.raises((ValueError, ValidationError)):
        validate(op, params)


def test_valid_operations_pass() -> None:
    validate(
        "container.run",
        {
            "name": "d1-shop-staging-3",
            "image": "registry:5000/acme/shop@sha256:" + "a" * 64,
            "deployment_id": "x",
            "container_port": 8080,
            "env": {"A": "1"},
        },
    )
    validate(
        "proxy.route",
        {
            "route_id": "env-1",
            "hosts": ["shop.example.test"],
            "upstream_port": 32768,
            "proxy": {
                "image": "traefik:v3.3.6",
                "acme_directory": "https://acme.example/dir",
                "acme_email": "o@example.test",
            },
        },
    )
    assert _deep_merge({"env": {"A": "1"}, "x": 1}, {"env": {"B": "2"}}) == {
        "env": {"A": "1", "B": "2"},
        "x": 1,
    }
