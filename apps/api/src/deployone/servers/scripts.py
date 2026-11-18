"""The shell DeployOne runs on a server, in one place.

Every script is POSIX ``sh`` (Debian, Ubuntu, Fedora, Alpine), idempotent, and built only
from values DeployOne validated (server-side settings, never request text). The same
snippets serve the SSH registration (servers/setup.py) and the one-line manual install
(``curl .../agent/v1/install.sh | sh``, gateway/router.py).
"""

from __future__ import annotations

import json
import shlex

AGENT_BIN = "/usr/local/bin/deployone-agent"
AGENT_CONFIG = "/etc/deployone/agent.json"
AGENT_DATA = "/var/lib/deployone"
AGENT_PID = "/var/run/deployone-agent.pid"
AGENT_LOG = "/var/log/deployone-agent.log"

DETECT = r"""
uname -s; uname -m
if [ -r /etc/os-release ]; then . /etc/os-release; echo "${PRETTY_NAME:-$ID}"; else echo unknown; fi
id -u
"""

# Is Docker installed, and is its daemon answering?
DOCKER_STATE = r"""
if ! command -v docker >/dev/null 2>&1; then echo missing; exit 0; fi
if docker info >/dev/null 2>&1; then echo running; else echo stopped; fi
"""

DOCKER_VERSION = "docker version --format '{{.Server.Version}}'"
DOCKER_INFO = "docker info --format '{{json .}}'"


def install_docker() -> str:
    """Docker from the distribution (Alpine) or Docker's official convenience script."""
    return r"""
set -e
if command -v docker >/dev/null 2>&1; then exit 0; fi
if command -v apk >/dev/null 2>&1; then
  apk add --no-cache docker
elif command -v curl >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
elif command -v wget >/dev/null 2>&1; then
  wget -qO- https://get.docker.com | sh
else
  echo "neither apk, curl nor wget is available to install Docker" >&2; exit 3
fi
"""


def configure_registry(registry_host: str, insecure: bool) -> str:
    """Let the daemon pull from a plain-HTTP registry (local stacks only). An existing
    daemon.json is never overwritten: it is reported, and the operator adds the entry."""
    if not insecure:
        return "true"
    content = json.dumps({"insecure-registries": [registry_host]})
    host = shlex.quote(registry_host)
    return f"""
mkdir -p /etc/docker
if [ ! -f /etc/docker/daemon.json ]; then
  printf '%s\\n' {shlex.quote(content)} > /etc/docker/daemon.json
  echo written
elif grep -q {host} /etc/docker/daemon.json; then
  echo present
else
  echo "keep: /etc/docker/daemon.json exists without {registry_host} in insecure-registries"
fi
"""


START_DOCKER = r"""
if docker info >/dev/null 2>&1; then
  if [ "${RESTART:-0}" = 1 ]; then :; else echo running; exit 0; fi
fi
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
  systemctl enable docker >/dev/null 2>&1 || true
  if [ "${RESTART:-0}" = 1 ]; then systemctl restart docker; else systemctl start docker; fi
elif command -v rc-service >/dev/null 2>&1 && [ -d /run/openrc ]; then
  rc-update add docker default >/dev/null 2>&1 || true
  if [ "${RESTART:-0}" = 1 ]; then rc-service docker restart; else rc-service docker start; fi
else
  # No init system (a container, a minimal image): run the daemon in the background.
  if [ -f /var/run/docker.pid ]; then
    kill "$(cat /var/run/docker.pid)" 2>/dev/null || true
    sleep 2
  fi
  nohup dockerd >/var/log/dockerd.log 2>&1 &
fi
i=0
while [ $i -lt 60 ]; do
  if docker info >/dev/null 2>&1; then echo started; exit 0; fi
  i=$((i+1)); sleep 1
done
echo "the Docker daemon did not come up within 60s" >&2
tail -n 20 /var/log/dockerd.log 2>/dev/null >&2 || true
exit 4
"""


def agent_config(
    *,
    gateway_url: str,
    enrollment_token: str,
    server_id: str,
    allowed_registries: list[str],
) -> str:
    return json.dumps(
        {
            "gateway_url": gateway_url.rstrip("/"),
            "enrollment_token": enrollment_token,
            "server_id": server_id,
            "data_dir": AGENT_DATA,
            "allowed_registries": allowed_registries,
        },
        indent=2,
    )


SYSTEMD_UNIT = f"""[Unit]
Description=Euron Open DeployOne server agent
After=network-online.target docker.service
Wants=network-online.target

[Service]
ExecStart={AGENT_BIN} run --config {AGENT_CONFIG}
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""

OPENRC_SCRIPT = f"""#!/sbin/openrc-run
description="Euron Open DeployOne server agent"
command="{AGENT_BIN}"
command_args="run --config {AGENT_CONFIG}"
command_background=true
pidfile="{AGENT_PID}"
output_log="{AGENT_LOG}"
error_log="{AGENT_LOG}"
depend() {{ need net; after docker; }}
"""


def start_agent() -> str:
    """(Re)start the agent under the init system there is, or in the background."""
    return f"""
set -e
mkdir -p {AGENT_DATA}
chmod 700 {AGENT_DATA}
rm -f {AGENT_DATA}/credentials.json
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
  printf '%s' {shlex.quote(SYSTEMD_UNIT)} > /etc/systemd/system/deployone-agent.service
  systemctl daemon-reload
  systemctl enable deployone-agent >/dev/null 2>&1
  systemctl restart deployone-agent
  echo systemd
elif command -v rc-service >/dev/null 2>&1 && [ -d /run/openrc ]; then
  printf '%s' {shlex.quote(OPENRC_SCRIPT)} > /etc/init.d/deployone-agent
  chmod 755 /etc/init.d/deployone-agent
  rc-update add deployone-agent default >/dev/null 2>&1 || true
  rc-service deployone-agent restart
  echo openrc
else
  if [ -f {AGENT_PID} ]; then kill "$(cat {AGENT_PID})" 2>/dev/null || true; sleep 1; fi
  nohup {AGENT_BIN} run --config {AGENT_CONFIG} >>{AGENT_LOG} 2>&1 &
  echo $! > {AGENT_PID}
  echo background
fi
"""


def install_script(
    *,
    gateway_url: str,
    enrollment_token: str,
    server_id: str,
    allowed_registries: list[str],
    registry_host: str,
    registry_insecure: bool,
) -> str:
    """``curl -fsSL <gateway>/agent/v1/install.sh?token=... | sh``: the manual path to the
    same end state as SSH registration (Docker present and running, the agent enrolled)."""
    config = agent_config(
        gateway_url=gateway_url,
        enrollment_token=enrollment_token,
        server_id=server_id,
        allowed_registries=allowed_registries,
    )
    base = gateway_url.rstrip("/")
    return f"""#!/bin/sh
# Euron Open DeployOne: install the server agent. Run as root.
set -e
if [ "$(id -u)" != 0 ]; then echo "run this as root (sudo sh)" >&2; exit 1; fi
# Each step runs in its own subshell: their early "exit 0" (nothing to do) must not end
# this script.
(
{install_docker()}
)
(
{configure_registry(registry_host, registry_insecure)}
)
(
{START_DOCKER}
)
case "$(uname -m)" in
  x86_64|amd64) ARCH=amd64 ;;
  aarch64|arm64) ARCH=arm64 ;;
  *) echo "unsupported architecture $(uname -m)" >&2; exit 1 ;;
esac
TMP="$(mktemp)"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "{base}/agent/v1/download/linux-$ARCH" -o "$TMP"
else
  wget -qO "$TMP" "{base}/agent/v1/download/linux-$ARCH"
fi
install -m 0755 "$TMP" {AGENT_BIN}
rm -f "$TMP"
mkdir -p /etc/deployone
umask 077
printf '%s\\n' {shlex.quote(config)} > {AGENT_CONFIG}
(
{start_agent()}
)
echo "DeployOne agent installed; it enrolls with the control plane in a few seconds."
"""
