"""SSH to a server being registered, in pure Python (asyncssh).

Host keys are trusted on first use: the first connection records the server's key, every
later one trusts exactly that key and is refused before authenticating if the server
presents another. Commands run with a timeout and their output is returned to the caller,
which streams it to the setup log after redaction.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncssh

from deployone.core.net import HostRefusedError, vet_host


class SSHError(Exception):
    """Connecting, authenticating or running a command over SSH failed. ``code`` says why."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class KeyPair:
    private_openssh: str
    public_openssh: str


def generate_keypair(comment: str) -> KeyPair:
    key = asyncssh.generate_private_key("ssh-ed25519", comment=comment)
    return KeyPair(
        private_openssh=key.export_private_key().decode(),
        public_openssh=key.export_public_key().decode().strip(),
    )


def public_from_private(private_openssh: str) -> str:
    """The public half of a pasted private key; raises SSHError for anything unusable."""
    try:
        key = asyncssh.import_private_key(private_openssh)
    except (asyncssh.KeyImportError, ValueError) as exc:
        raise SSHError(
            "That is not an unencrypted OpenSSH or PEM private key (passphrases are not "
            "supported in 0.1.0)",
            "invalid_private_key",
        ) from exc
    return str(key.export_public_key().decode().strip())


def fingerprint(public_openssh: str) -> str:
    return str(asyncssh.import_public_key(public_openssh).get_fingerprint("sha256"))


@dataclass(frozen=True)
class RunResult:
    exit_status: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_status == 0

    @property
    def output(self) -> str:
        return (self.stdout + ("\n" if self.stdout and self.stderr else "") + self.stderr).strip()


class Shell:
    """An authenticated SSH connection with a timeout on every command."""

    def __init__(self, conn: asyncssh.SSHClientConnection, command_timeout_s: float) -> None:
        self._conn = conn
        self._timeout = command_timeout_s
        key = conn.get_server_host_key()
        self.host_key = key.export_public_key().decode().strip() if key else ""

    async def run(self, command: str, *, timeout_s: float | None = None) -> RunResult:
        try:
            result = await asyncio.wait_for(
                self._conn.run(command, check=False),
                timeout=timeout_s or self._timeout,
            )
        except TimeoutError as exc:
            raise SSHError(
                f"A setup command did not finish within {timeout_s or self._timeout:.0f}s",
                "ssh_timeout",
            ) from exc
        except (asyncssh.Error, OSError) as exc:
            raise SSHError(f"The SSH connection failed: {exc}", "ssh_failed") from exc

        def text(value: object) -> str:
            if isinstance(value, bytes):
                return value.decode(errors="replace")
            return str(value or "")

        return RunResult(
            int(result.exit_status if result.exit_status is not None else 255),
            text(result.stdout),
            text(result.stderr),
        )

    async def write_file(self, path: str, data: bytes, mode: int = 0o600) -> None:
        try:
            async with self._conn.start_sftp_client() as sftp:
                async with sftp.open(path, "wb") as f:
                    await f.write(data)
                await sftp.chmod(path, mode)
        except (asyncssh.Error, OSError) as exc:
            raise SSHError(f"Copying a file to the server failed: {exc}", "sftp_failed") from exc


@asynccontextmanager
async def connect(
    *,
    host: str,
    port: int,
    username: str,
    private_key: str,
    known_host_key: str | None,
    connect_timeout_s: float,
    command_timeout_s: float,
    allow_private: bool = True,
) -> AsyncIterator[Shell]:
    """An SSH session. ``known_host_key`` (OpenSSH public key text) pins the server's host
    key; without it any key is accepted and the caller records what was presented.

    The host is judged again here, as resolved now (a name that has since been pointed at
    instance metadata, or at a private address under ``allow_private=False``, is refused),
    and the session connects to the address that was approved."""
    try:
        address = await vet_host(host, port, allow_private=allow_private)
    except HostRefusedError as exc:
        raise SSHError(exc.message, exc.code) from exc
    try:
        key = asyncssh.import_private_key(private_key)
    except (asyncssh.KeyImportError, ValueError) as exc:
        raise SSHError("The stored SSH key could not be read", "invalid_private_key") from exc
    known_hosts: object = None
    if known_host_key:
        known_hosts = ([asyncssh.import_public_key(known_host_key)], [], [])
    try:
        conn = await asyncio.wait_for(
            asyncssh.connect(
                address,
                port=port,
                username=username,
                client_keys=[key],
                known_hosts=known_hosts,
                agent_path=None,
                password=None,
                kbdint_auth=False,
                preferred_auth="publickey",
                keepalive_interval=15,
            ),
            timeout=connect_timeout_s,
        )
    except TimeoutError as exc:
        raise SSHError(
            f"No SSH answer from {host}:{port} within {connect_timeout_s:.0f}s. Check the "
            "address, the port and the server's firewall",
            "ssh_unreachable",
        ) from exc
    except asyncssh.HostKeyNotVerifiable as exc:
        raise SSHError(
            "The server presented a different host key than the one recorded at "
            "registration. If you rebuilt the server, remove and register it again",
            "host_key_changed",
        ) from exc
    except asyncssh.PermissionDenied as exc:
        raise SSHError(
            f"The server refused the key for {username}. Add DeployOne's public key to "
            f"~{username}/.ssh/authorized_keys and try again",
            "ssh_auth_failed",
        ) from exc
    except (asyncssh.Error, OSError) as exc:
        raise SSHError(f"Could not connect to {host}:{port}: {exc}", "ssh_unreachable") from exc
    try:
        yield Shell(conn, command_timeout_s)
    finally:
        conn.close()
        await conn.wait_closed()
