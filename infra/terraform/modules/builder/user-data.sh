#!/bin/bash
# Build host bootstrap: Docker Engine on ${port} with mutual TLS (no plain socket on the
# network), certificates from Secrets Manager, and a periodic prune of build cache older
# than ${prune_hours} hours.
set -euo pipefail
dnf install -y docker jq
mkdir -p /etc/docker/tls
aws secretsmanager get-secret-value --region "${region}" --secret-id "${secret_id}" --query SecretString --output text > /root/tls.json
jq -r .ca /root/tls.json > /etc/docker/tls/ca.pem
jq -r .cert /root/tls.json > /etc/docker/tls/cert.pem
jq -r .key /root/tls.json > /etc/docker/tls/key.pem
shred -u /root/tls.json
chmod 600 /etc/docker/tls/key.pem
cat > /etc/docker/daemon.json <<JSON
{
  "hosts": ["unix:///var/run/docker.sock", "tcp://0.0.0.0:${port}"],
  "tls": true,
  "tlsverify": true,
  "tlscacert": "/etc/docker/tls/ca.pem",
  "tlscert": "/etc/docker/tls/cert.pem",
  "tlskey": "/etc/docker/tls/key.pem",
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
JSON
mkdir -p /etc/systemd/system/docker.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/bin/dockerd\n' > /etc/systemd/system/docker.service.d/override.conf
systemctl daemon-reload
systemctl enable --now docker
cat > /etc/cron.hourly/deployone-prune <<CRON
#!/bin/sh
docker builder prune --force --filter until=${prune_hours}h >/dev/null 2>&1
docker image prune --all --force --filter until=${prune_hours}h >/dev/null 2>&1
CRON
chmod 755 /etc/cron.hourly/deployone-prune
