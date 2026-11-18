from __future__ import annotations

from pathlib import Path

import yaml

from deployone.cli import build_parser
from deployone.openapi import spec, to_yaml

DOC = Path(__file__).resolve().parents[5] / "docs/api/openapi.yaml"


def test_openapi_document_matches_the_app() -> None:
    """docs/api/openapi.yaml is the published contract: regenerate it with make openapi."""
    assert yaml.safe_load(DOC.read_text()) == yaml.safe_load(to_yaml(spec()))


def test_every_command_parses() -> None:
    p = build_parser()
    for argv in (
        ["serve"],
        ["gateway", "--port", "9"],
        ["worker"],
        ["migrate"],
        ["seed"],
        ["openapi"],
        ["mockgithub"],
        ["create-admin", "--email", "a@b.c"],
        ["revision", "-m", "x"],
    ):
        assert p.parse_args(argv).command == argv[0]


def test_every_tenant_table_carries_a_mandatory_org_id() -> None:
    """A10, structurally: every table that holds tenant data has a NOT NULL org_id, so a
    ScopedRepository can always filter on it."""
    from deployone.core.db import Base, import_all_models

    import_all_models()
    instance_level = {
        "users",
        "organizations",
        "memberships",
        "revoked_sessions",
        "audit_logs",
        "worker_heartbeats",
        "system_keys",
    }
    for name, table in Base.metadata.tables.items():
        if name in instance_level:
            continue
        assert "org_id" in table.c and not table.c.org_id.nullable, name
