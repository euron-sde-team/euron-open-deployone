from __future__ import annotations

import json

import pytest

from deployone.servers import scripts
from deployone.servers.ssh import SSHError, fingerprint, generate_keypair, public_from_private


def test_install_script_carries_its_token_and_reaches_the_same_end_state() -> None:
    script = scripts.install_script(
        gateway_url="https://agents.example.test/",
        enrollment_token="d1e_" + "t" * 30,
        server_id="s-1",
        allowed_registries=["registry.example.test"],
        registry_host="registry.example.test",
        registry_insecure=False,
    )
    assert script.startswith("#!/bin/sh") and "d1e_" + "t" * 30 in script
    assert "https://agents.example.test/agent/v1/download/linux-$ARCH" in script
    assert "get.docker.com" in script and "deployone-agent.service" in script
    assert "insecure-registries" not in script


def test_install_script_runs_to_the_end_when_docker_is_already_there(tmp_path: object) -> None:
    """Regression: the Docker step's early "exit 0" used to end the whole installer."""
    import subprocess
    from pathlib import Path

    script = scripts.install_script(
        gateway_url="https://g.test",
        enrollment_token="d1e_x",
        server_id="s",
        allowed_registries=["r"],
        registry_host="r",
        registry_insecure=False,
    )
    steps = script.split('case "$(uname -m)" in')[0]
    probe = Path(str(tmp_path)) / "probe.sh"
    # Everything before the download, with docker present and running, then a marker.
    probe.write_text(
        steps.replace('if [ "$(id -u)" != 0 ]', "if false")
        .replace("docker info", "true")
        .replace("command -v docker", "true")
        + "\necho reached-the-agent-step\n"
    )
    out = subprocess.run(["sh", str(probe)], capture_output=True, text=True, timeout=30)
    assert "reached-the-agent-step" in out.stdout, out.stderr


def test_registry_and_config_snippets() -> None:
    assert scripts.configure_registry("r:5000", False) == "true"
    snippet = scripts.configure_registry("r:5000", True)
    assert '"insecure-registries": ["r:5000"]' in snippet and "keep:" in snippet
    config = json.loads(
        scripts.agent_config(
            gateway_url="http://g/",
            enrollment_token="d1e_x",
            server_id="s",
            allowed_registries=["r:5000"],
        )
    )
    assert config == {
        "gateway_url": "http://g",
        "enrollment_token": "d1e_x",
        "server_id": "s",
        "data_dir": "/var/lib/deployone",
        "allowed_registries": ["r:5000"],
    }
    assert "systemctl" in scripts.start_agent() and "rc-service" in scripts.START_DOCKER


def test_ssh_keys() -> None:
    pair = generate_keypair("deployone@edge")
    assert pair.public_openssh.startswith("ssh-ed25519 ") and pair.public_openssh.endswith(
        "deployone@edge"
    )
    assert public_from_private(pair.private_openssh).split()[:2] == pair.public_openssh.split()[:2]
    assert fingerprint(pair.public_openssh).startswith("SHA256:")
    with pytest.raises(SSHError):
        public_from_private("-----BEGIN NOTHING-----")
