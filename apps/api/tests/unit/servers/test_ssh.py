from __future__ import annotations

import pytest

from deployone.servers.ssh import SSHError, connect, generate_keypair


async def _connect(host: str, *, allow_private: bool) -> None:
    async with connect(
        host=host,
        port=22,
        username="root",
        private_key=generate_keypair("t").private_openssh,
        known_host_key=None,
        connect_timeout_s=1,
        command_timeout_s=1,
        allow_private=allow_private,
    ):
        pytest.fail("must not connect")


@pytest.mark.parametrize(
    ("host", "allow_private", "code"),
    [
        ("169.254.169.254", True, "host_refused"),
        ("0xa9fea9fe", True, "host_refused"),
        ("127.0.0.1", False, "host_refused"),
        ("10.0.0.5", False, "host_refused"),
        ("no-such-host.invalid", True, "host_unresolved"),
    ],
)
async def test_hosts_are_judged_again_before_connecting(
    host: str, allow_private: bool, code: str
) -> None:
    with pytest.raises(SSHError) as err:
        await _connect(host, allow_private=allow_private)
    assert err.value.code == code
