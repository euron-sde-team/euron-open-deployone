# Troubleshooting

## "Deploying to production answers 409 `confirmation_required`"

This is the product working as designed (acceptance criterion A3). A production environment
only receives a release through the two-step confirmation: prepare it (`POST
/api/v1/confirmations`, admins), then confirm it yourself with the one-time token and the
digest (`POST /api/v1/confirmations/{id}/begin`). In the dashboard: **Release to production**
on the environment. There is no flag, role or header that skips it. See
[confirmations.md](../architecture/confirmations.md).

## "Confirming says `release_changed`"

Something the release covers changed after it was prepared: a variable or secret was added,
removed or re-set, a domain was attached or detached, the environment's port, health path or
server changed, or another release went live there. Prepare it again; you will see what would
run now. This is deliberate: you confirm what will actually run.

## "Confirming says `not_your_confirmation`, `token_mismatch` or `digest_mismatch`"

Only the person who prepared a release can confirm it, with the token returned when it was
prepared (shown once, kept by the dashboard in that browser tab only) and the digest shown with
it. Opening the confirmation in another tab or browser loses the token: cancel it and prepare
again. `confirmation_expired` means `CONFIRMATION_TTL_S` (default 15 minutes) passed.

## "A push did not deploy"

Check, in order: the repository's webhook was created (the project page says "No webhook" with
GitHub's reason if it was refused: the token needs permission to create webhooks); the environment tracks
the pushed branch and has **auto-deploy** on; it is not production (production never deploys
on a push); `deployone_webhooks_total{outcome="bad_signature"}` is not climbing (a webhook
secret mismatch, for example a hook created by hand). The webhook response lists the
deployments it started and `production_not_deployed`.

## "The build failed at `clone`"

The token cannot read the repository, the branch does not exist, or GitHub is unreachable
(`GITHUB_API_URL`, the worker's outbound HTTPS). Branch names must match
`[A-Za-z0-9._/-]` and clone URLs must be `http(s)`.

## "The build failed: No Dockerfile"

DeployOne 0.1.0 builds from a Dockerfile only (buildpacks and framework detection are Roadmap).
Set the repository's Dockerfile path and build context; both must stay inside the repository.

## "The build failed at `builder`"

The worker cannot reach the build daemon. Locally: `make logs SERVICE=builder`, and check the
`buildercerts` volume exists (a `make down` removes it, `make up` recreates it). On AWS: the
build host's security group must allow the worker on 2376, and `BUILDER_*_PEM` must be the
client half of the same CA. `GET /api/v1/system` shows `builder_reachable`.

## "The release failed at `health`"

The new container did not answer `GET <health path>` below 400 within
`RELEASE_HEALTH_TIMEOUT_S`, or it exited. The release log shows the container's last lines. Check
the environment's **container port** is the port the app listens on and its **health path**
exists. The previous release kept serving, as designed (A6).

## "The release failed at `pull` with a registry error"

Locally the stand-in servers trust the plain-HTTP registry because setup added it to Docker's
`insecure-registries`; on a real server with an existing `/etc/docker/daemon.json`, setup does
not overwrite that file and reports it: add the registry yourself. With ECR, the worker sends a
fresh token with each pull; check the worker's task role can call `ecr:GetAuthorizationToken`.

## "Server setup failed"

The setup log on the server page names the step. Common codes:

| Code | Meaning |
| --- | --- |
| `ssh_unreachable` | No SSH answer: address, port, firewall (on AWS, `server_ssh_cidrs`) |
| `ssh_auth_failed` | The server refused the key: run the shown `authorized_keys` command on the server as the user DeployOne connects as |
| `host_key_changed` | The server presents a different host key than at registration. If you rebuilt it, remove and register it again |
| `no_privileges` | The user is not root and cannot `sudo -n` |
| `unsupported_os` / `unsupported_arch` | Linux on amd64 or arm64 only |
| `agent_not_enrolled` | The agent started but never reached `AGENT_GATEWAY_URL`: it must be reachable from the server |
| `agent_missing` | The agent binary for that architecture is not in `AGENT_BINARIES_DIR` |

## "A domain stays `issuing`, then `failed`"

Traefik obtains certificates with the HTTP-01 challenge, so the hostname's DNS must point at
the server and port 80 must be reachable from the ACME CA. The domain moves to `issuing` only
once the environment has a live release. Locally, Pebble's DNS (`challtestsrv`) answers every
name with the demo server, so this only fails when the release itself is not live.

## "The live log never shows lines"

The dashboard follows logs over a WebSocket and falls back to polling when a proxy in between
does not pass WebSockets. Runtime lines come from the agent: if the server is offline, there
are none. Release and runtime streams expire after `LOG_STREAM_TTL_S`; build and setup logs are
then read from the archive.

## "The API fails to boot in production with `unsafe production configuration`"

`Settings.guard()` lists every problem in one message: weak or equal `SESSION_SECRET` and
`LOCAL_MASTER_KEY`, `COOKIE_SECURE` not true, `STORAGE=local`, `CORS_ORIGINS` with `*`,
`PUBLIC_URL` or `AGENT_GATEWAY_URL` not https, `BUILDER_TLS=false`, `REGISTRY_INSECURE=true`, a
non-https ACME directory, an endpoint override with `DEPLOYONE_CLOUD=aws`, or no `REDIS_URL`.
See [configuration.md](configuration.md).

## "`InvalidCiphertextException` from KMS locally"

Values were sealed under a KMS key that Floci no longer has (its volume was recreated while
Postgres kept the ciphertext). `make down && make up && make demo` starts both fresh together.

## "`make up` fails with a port already in use"

Another process holds one of DeployOne's ports (see [quickstart-local.md](quickstart-local.md)).
Set the matching `DEPLOYONE_*_PORT` in `deploy/compose/.env`, or stop the other process. Never
use 3000, 3001, 5060, 4040 or 8081.

## "`make up` fails on the builder or `vps-1`"

Both run their own Docker Engine and need privileged containers. Rootless Docker and some
locked-down Docker Desktop settings refuse them.

## "`make demo` takes long or fails"

It registers a server over SSH and runs several real builds and releases; a few minutes is
normal. Follow it with `make logs SERVICE=worker`. If it failed halfway, a second `make demo`
finds the organization and stops without finishing it, so start clean with `make down && make up
&& make demo`.

If setup fails with "The server agent did not pick this up in time" and the agent log
(`docker exec deployone-vps-1-1 cat /var/log/deployone-agent.log`) shows the job finishing
many minutes after it was delivered, the Docker VM was suspended (a laptop going to sleep
pauses every container, and agent jobs expire after `AGENT_JOB_TTL_S`, 300 s). On macOS,
`caffeinate -i make demo` keeps the machine awake for the run. A first run also pulls the
Traefik image from Docker Hub onto the stand-in VPS; an `unauthorized` or rate-limit answer
from Docker Hub there is transient, so retry later.

## "`make e2e` or `make qa` cannot sign in"

Both need `make demo` first and read `DEPLOYONE_DEMO_PASSWORD` from `deploy/compose/.env`. If you
regenerated `.env` after seeding, the seeded users still have the old password: `make down &&
make up && make demo`.

## "`make down` deleted my data"

By design: it removes the stack's volumes along with the containers.
