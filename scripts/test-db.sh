#!/usr/bin/env bash
# Make sure everything the integration suite talks to is running: Postgres, Redis, the
# registry, the build daemon, the ACME test CAs and their DNS, and the test server
# (vps-test). Reuses the Compose services when the stack is up; otherwise starts just
# those. Copies the build daemon's client certificate (mutual TLS) to apps/api/.data so
# the in-process worker can reach it, the way the worker container does.
# Tests never use a host-installed Postgres, Redis or Docker daemon for builds.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/deploy/compose/.env"
"$ROOT/scripts/gen-local-env.sh" >/dev/null
DC=(docker compose --env-file "$ENV_FILE" -f "$ROOT/deploy/compose/compose.yaml" --profile test)
"${DC[@]}" build vps-1 >/dev/null
"${DC[@]}" up -d --wait postgres redis registry builder challtestsrv pebble pebble-short vps-test
mkdir -p "$ROOT/apps/api/.data/builder-certs"
builder="$("${DC[@]}" ps -q builder)"
for f in ca.pem cert.pem key.pem; do
  docker cp "$builder:/certs/client/$f" "$ROOT/apps/api/.data/builder-certs/$f" >/dev/null
done
chmod 600 "$ROOT/apps/api/.data/builder-certs/key.pem"
# The agent binaries the in-process worker copies to the test server over SFTP, built
# from this checkout (the API image builds the same ones).
mkdir -p "$ROOT/apps/api/.data/agent-bin"
docker run --rm -v "$ROOT/apps/agent:/src:ro" -v "$ROOT/apps/api/.data/agent-bin:/out" \
  -v deployone-go-cache:/root/.cache -w /src golang:1.24.9-alpine3.22 sh -c \
  'for a in amd64 arm64; do CGO_ENABLED=0 GOOS=linux GOARCH=$a go build -trimpath -ldflags "-s -w" -o /out/deployone-agent-linux-$a ./cmd/deployone-agent || exit 1; done'
