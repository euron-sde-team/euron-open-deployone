"""Cloning a repository into a throwaway workspace with the system ``git``.

The token (when the repository is private) never appears in a command line, a remote URL
or the workspace's git config: ``GIT_ASKPASS`` points at a script that prints it from the
environment of that one git process. Every git call has fixed arguments (no shell), a
timeout, and no access to the worker's own git configuration or credential helpers.
"""

from __future__ import annotations

import asyncio
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{7,40}$")
BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,255}$")


class GitError(Exception):
    def __init__(self, message: str, output: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.output = output


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    message: str
    author: str


def _env(askpass: Path | None, token: str | None) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(askpass.parent if askpass else "/tmp"),  # noqa: S108 git needs a HOME; nothing is written
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "LC_ALL": "C",
    }
    if askpass and token:
        env["GIT_ASKPASS"] = str(askpass)
        env["D1_GIT_TOKEN"] = token
    return env


async def _git(args: list[str], *, cwd: Path, env: dict[str, str], timeout_s: float) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise GitError(f"git {args[0]} did not finish within {timeout_s:.0f}s") from exc
    text = out.decode(errors="replace")
    if proc.returncode != 0:
        raise GitError(f"git {args[0]} failed (exit {proc.returncode})", text)
    return text


async def clone(
    url: str,
    branch: str,
    dest: Path,
    *,
    sha: str | None,
    token: str | None,
    timeout_s: float,
) -> tuple[CommitInfo, list[str]]:
    """Clone ``branch`` (shallow when the server supports it) into ``dest`` and check out
    ``sha`` if given. Returns the commit and the lines git printed."""
    if not BRANCH.match(branch) or branch.startswith("-"):
        raise GitError(f"Refusing branch name {branch!r}")
    if sha is not None and not SHA.match(sha):
        raise GitError(f"Refusing commit {sha!r}")
    if not url.startswith(("https://", "http://")):
        raise GitError("Only http(s) clone URLs are supported")
    dest.parent.mkdir(parents=True, exist_ok=True)
    askpass: Path | None = None
    if token:
        askpass = dest.parent / f".askpass-{dest.name}"
        askpass.write_text(
            '#!/bin/sh\ncase "$1" in Username*) echo x-access-token ;; *) echo "$D1_GIT_TOKEN" ;; '
            "esac\n"
        )
        askpass.chmod(stat.S_IRWXU)
    env = _env(askpass, token)
    lines: list[str] = []
    try:
        try:
            out = await _git(
                [
                    "clone",
                    "--depth",
                    "50",
                    "--single-branch",
                    "--branch",
                    branch,
                    "--",
                    url,
                    str(dest),
                ],
                cwd=dest.parent,
                env=env,
                timeout_s=timeout_s,
            )
        except GitError as exc:
            # Dumb-HTTP servers (and some proxies) cannot serve shallow clones.
            if "shallow" not in exc.output and "dumb" not in exc.output:
                raise
            out = await _git(
                ["clone", "--single-branch", "--branch", branch, "--", url, str(dest)],
                cwd=dest.parent,
                env=env,
                timeout_s=timeout_s,
            )
        lines += out.splitlines()
        if sha:
            try:
                await _git(
                    ["checkout", "--quiet", "--detach", sha], cwd=dest, env=env, timeout_s=60
                )
            except GitError:
                lines += (
                    await _git(
                        ["fetch", "--unshallow", "origin"], cwd=dest, env=env, timeout_s=timeout_s
                    )
                ).splitlines()
                await _git(
                    ["checkout", "--quiet", "--detach", sha], cwd=dest, env=env, timeout_s=60
                )
        info = await _git(
            ["log", "-1", "--format=%H%x00%an%x00%s"], cwd=dest, env=env, timeout_s=30
        )
    finally:
        if askpass is not None:
            askpass.unlink(missing_ok=True)
    full, author, subject = ([*info.strip().split("\x00"), "", ""])[:3]
    return CommitInfo(sha=full, message=subject, author=author), lines
