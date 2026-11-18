from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

import pytest

from deployone.builds import builder
from deployone.core.config import Settings


def test_pems_from_the_environment_are_written_owner_only(tmp_path: Path) -> None:
    s = Settings(
        builder_cert_dir=str(tmp_path / "certs"),
        builder_ca_pem="CA",
        builder_cert_pem="CERT",
        builder_key_pem="KEY",
    )
    d = builder.cert_dir(s)
    assert (d / "key.pem").read_text() == "KEY" and (d / "ca.pem").read_text() == "CA"
    assert stat.S_IMODE((d / "key.pem").stat().st_mode) == 0o600
    # Unchanged PEMs are not rewritten; a rotated one is.
    builder.cert_dir(s.model_copy(update={"builder_key_pem": "KEY2"}))
    assert (d / "key.pem").read_text() == "KEY2"


def test_a_mounted_cert_dir_is_used_as_is(tmp_path: Path) -> None:
    s = Settings(builder_cert_dir=str(tmp_path / "mounted"))
    assert builder.cert_dir(s) == tmp_path / "mounted" and not (tmp_path / "mounted").exists()


class _ExistsError(Exception):
    pass


class _Ecr:
    class exceptions:  # noqa: N801 mirrors boto3's client.exceptions namespace
        RepositoryAlreadyExistsException = _ExistsError

    def __init__(self, exists: bool) -> None:
        self.exists = exists
        self.calls: list[dict[str, Any]] = []

    def create_repository(self, **kw: Any) -> None:
        self.calls.append(kw)
        if self.exists:
            raise _ExistsError


@pytest.mark.parametrize("exists", [False, True])
def test_ecr_repositories_are_created_once(monkeypatch: pytest.MonkeyPatch, exists: bool) -> None:
    ecr = _Ecr(exists)
    monkeypatch.setattr(builder, "aws_client", lambda _s, _n: ecr)
    s = Settings(registry_auth="ecr", registry_host="1.dkr.ecr.eu-west-1.amazonaws.com/apps")
    builder.ensure_repository(s, f"{s.registry_host}/northwind/storefront")
    assert ecr.calls[0]["repositoryName"] == "apps/northwind/storefront"
    assert ecr.calls[0]["imageTagMutability"] == "IMMUTABLE"


def test_plain_registries_need_no_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "aws_client", lambda _s, _n: pytest.fail("no AWS call"))
    builder.ensure_repository(Settings(), "localhost:6250/northwind/storefront")
