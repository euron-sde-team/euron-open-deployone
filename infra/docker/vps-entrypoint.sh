#!/bin/sh
# The "server": prepare what a Docker daemon needs inside a container (the upstream dind
# helper does the cgroup and mount setup), authorize the keys given in AUTHORIZED_KEYS,
# and run sshd. Docker itself is left stopped: registering the server starts it.
set -e
ssh-keygen -A >/dev/null
if [ -n "${AUTHORIZED_KEYS:-}" ]; then
  printf '%s\n' "$AUTHORIZED_KEYS" > /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
fi
exec /usr/local/bin/dind /usr/sbin/sshd -D -e
