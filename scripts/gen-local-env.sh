#!/usr/bin/env bash
# Write deploy/compose/.env with random, local-only secrets (once; never overwrites).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
f="$ROOT/deploy/compose/.env"
if [[ -f "$f" ]]; then
  echo "deploy/compose/.env exists (delete it to regenerate)"
  exit 0
fi
rand() { openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-"$1"; }
umask 077
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# The demo servers' SSH key: the public half is authorized on the stand-in VPS
# containers, the private half is what `make demo` registers them with. ssh-keygen ships
# with macOS and every Linux distribution; without it, generate the pair in a container.
if command -v ssh-keygen >/dev/null 2>&1; then
  ssh-keygen -q -t ed25519 -N '' -C deployone-demo -f "$tmp/key"
else
  docker run --rm -v "$tmp:/k" alpine:3 sh -c 'apk add -q openssh-keygen && ssh-keygen -q -t ed25519 -N "" -C deployone-demo -f /k/key && chmod 644 /k/key'
fi
# The signing secrets must differ (the API refuses to boot otherwise); independent draws
# of 64 characters always do. The demo password has upper and lower case letters and a
# digit, as the API's password policy requires. The private key is stored base64-encoded
# (Compose env files hold one line per value).
cat > "$f" <<ENV
SESSION_SECRET=$(rand 64)
LOCAL_MASTER_KEY=$(rand 64)
DEPLOYONE_DEMO_PASSWORD=Deploy-$(rand 10)-7
DEPLOYONE_MOCK_GITHUB_TOKEN=test-only-github-$(rand 24)
DEPLOYONE_DEMO_SSH_PUBLIC_KEY=$(cat "$tmp/key.pub")
DEPLOYONE_DEMO_SSH_PRIVATE_KEY=$(base64 < "$tmp/key" | tr -d '\n')
ENV
echo "wrote deploy/compose/.env"
