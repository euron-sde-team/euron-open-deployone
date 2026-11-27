# The server agent

`apps/agent` is the one component that runs on a team's own servers: a small Go binary
(`deployone-agent`, Go 1.26, standard library only, static, linux/amd64 and linux/arm64)
that connects out to the control plane's agent gateway, runs a fixed list of signed
operations against the server's own Docker Engine and Traefik, and ships the logs of the
containers it manages. It never listens on a port and has no shell operation (acceptance
criterion A9). Decision records: [ADR-0001](adr/0001-outbound-agent-signed-jobs.md),
[ADR-0007](adr/0007-go-agent-standard-library-only.md).

## Layout

| Package | Does |
| --- | --- |
| `cmd/deployone-agent` | `deployone-agent run --config /etc/deployone/agent.json`, and `version` |
| `internal/agent` | The main loop: enroll once, then heartbeat, ship logs, long-poll, verify, execute (up to 4 operations at once), report |
| `internal/gateway` | The HTTP client for `/agent/v1/*` (75s timeout for long-polls); 401 means the credential was revoked and the agent exits |
| `internal/envelope` | Ed25519 verification, target server, expiry and replay checks |
| `internal/ops` | The allowlist and every operation's parameter checks |
| `internal/docker` | A minimal Docker Engine API client over the unix socket |
| `internal/proxy` | Runs Traefik and writes its route files |
| `internal/probe` | Health checks, HTTP probes through the local proxy, TLS certificate probes |
| `internal/logship` | Follows managed containers' logs and ships them in batches |

## Files on the server

| Path | Mode | Holds |
| --- | --- | --- |
| `/usr/local/bin/deployone-agent` | 0755 | The binary, copied over SFTP by the setup (or downloaded by `install.sh`) |
| `/etc/deployone/agent.json` | 0600 | `gateway_url`, `server_id`, the one-time `enrollment_token`, `allowed_registries`, `data_dir` (default `/var/lib/deployone`), `docker_socket` (default `/var/run/docker.sock`) |
| `/var/lib/deployone/credentials.json` | 0600 | `agent_id`, `agent_secret`, `server_id`, the pinned `signing_key`, `heartbeat_s`, `poll_wait_s` |
| `/var/lib/deployone/proxy/dynamic/*.yml` | 0644 | Traefik route files, one per environment |
| `/var/lib/deployone/proxy/data/acme.json` | | Traefik's ACME account and certificates |

The agent runs under systemd (`Restart=always`), OpenRC, or in the background when the
server has no init system (`servers/scripts.py`).

## Enrollment

On start, if there are no credentials for the configured server id, the agent calls
`POST /agent/v1/enroll` with the enrollment token, its hostname, version, OS, architecture
and Docker version (retrying for about a minute while the gateway is unreachable, stopping
at once if the token is refused). The gateway checks the token's hash and expiry, issues an
agent secret (`d1a_...`, only its hash stored), clears the token, and returns the agent id,
the secret, the server id and the installation's Ed25519 public key. The agent refuses
credentials for a different server id, then writes them atomically (temp file and rename,
0600).

## The loop

- **Heartbeat** every `heartbeat_s` (`AGENT_HEARTBEAT_S`, default 15s): version, hostname,
  Docker facts and the number of managed containers. A server silent for
  `AGENT_OFFLINE_AFTER_S` (60s) is shown `offline`, and `ready` again on the next heartbeat.
- **Long-poll** `GET /agent/v1/jobs/next?wait=<poll_wait_s>` (default 25s): 204 when there is
  nothing, otherwise one signed envelope. The gateway marks the operation `delivered` under a
  row lock, so one operation is never delivered twice. Network errors back off from 1s to 30s.
- **Verify** the envelope (below). A refused envelope is logged and never acknowledged: there
  is no job id the agent could trust to report against.
- **Execute** with a deadline at the envelope's `expires_at`, then `POST
  /agent/v1/jobs/{id}/result` with `{ok, result, error}`, retried up to five times.

## Envelope verification

```
envelope = {"payload": base64(JSON), "signature": base64(Ed25519(payload bytes))}
JSON     = {"id", "server_id", "op", "params", "issued_at", "expires_at"}
```

1. The signature must verify over the exact decoded payload bytes with the public key pinned
   at enrollment (any key sent alongside is ignored).
2. `server_id` must be this agent's server.
3. `expires_at` must be in the future.
4. `id` must not have been seen in the last 24 hours (in-memory replay set).
5. Only then is the payload parsed, and each operation decodes its `params` with
   `DisallowUnknownFields`.

## The operations

Exactly these 11. The same list is `OPS` in `apps/api/src/deployone/agents/models.py` (and
the database CHECK `ck_agent_jobs_op`); `tests/unit/agents/test_ops.py` fails if the Python
and Go lists differ. The control plane validates parameters with Pydantic models
(`agents/schemas.py`) before queueing; the agent validates them again before acting.

| Operation | Parameters | Does, and refuses |
| --- | --- | --- |
| `docker.info` | none | Docker version, container and image counts, CPUs, memory, storage driver, managed containers running |
| `image.pull` | `image`, optional `auth` (sealed) | Pulls the image. Refused unless it matches the image pattern and starts with one of `allowed_registries` |
| `container.run` | `name`, `image`, `deployment_id`, `container_port`, `env` (secrets merged in at delivery), `labels`, optional `memory_mb` | Creates and starts a container named `d1-*` from an allowed registry, labelled `one.deployone.managed=true` and with its deployment id, port published on `127.0.0.1` only (random host port), `no-new-privileges`, never privileged, no host mounts, `unless-stopped`, json-file logs capped at 3 x 10 MB. Refuses to replace a same-named container it did not create, and caller labels outside `one.deployone.*` |
| `container.health` | `name`, `host_port`, `path`, `timeout_s` | GETs `http://127.0.0.1:<port><path>` every second until it answers below 400; fails early if the container exits; on failure returns the container's last 40 log lines |
| `container.stop` | `name` | Stops a managed `d1-*` container (absent counts as done) |
| `container.remove` | `name` | Removes a managed `d1-*` container |
| `proxy.ensure` | `proxy` settings | Runs Traefik as `d1-proxy` with exactly these settings (recreated when their hash changes): host network, entrypoints 80 and 443, a ping entrypoint on `127.0.0.1:8082`, the file provider on its route directory, the ACME resolver (`https://` directory required, HTTP-01, certificate duration), an optional CA bundle for a private ACME CA. No Docker socket |
| `proxy.route` | `route_id`, `hosts`, `upstream_port`, `tls`, `proxy` | Ensures the proxy, then writes `<route_id>.yml` atomically: an HTTPS router per hostname set with the ACME resolver, an HTTP router redirecting to HTTPS, one loopback upstream. Removes any other route file claiming one of these hostnames |
| `proxy.unroute` | `route_id` | Deletes the route file |
| `proxy.probe` | `host`, `path`, `scheme` | Requests `scheme://host/path` against the local proxy (127.0.0.1, right Host and SNI) until it answers below 400, up to 30s. Certificate validity is not judged here |
| `tls.probe` | `host` | Handshakes with the local proxy for `host` and reports the leaf certificate's subject, issuer, serial, validity and names (reported, not trusted: the control plane decides from the issuer whether it is the ACME certificate or Traefik's default) |

## Runtime log shipping

Every 2 seconds the shipper lists running containers labelled `one.deployone.managed=true`
with a deployment label and follows each one's logs (resuming after the last line it saw).
Lines (capped at 8,000 characters) go into a 10,000-line buffer and are sent in batches of up
to 500, at least every second, to `POST /agent/v1/logs`. When the control plane is
unreachable and the buffer is full, lines are dropped rather than blocking the container.
The gateway accepts lines only for deployments on this agent's own server, redacts them
against that environment's secret values, and appends them to `d1:logs:runtime:<deployment
id>`.

## Installing by hand (A12)

An admin can ask for a one-line command instead of the SSH setup (server page, "Or install
with one command", or `POST /api/v1/servers/{id}/install-command`):

```sh
curl -fsSL 'https://agents.example.com/agent/v1/install.sh?token=d1e_...' | sh
```

Run as root, it installs Docker if missing, downloads the agent for the server's
architecture from `/agent/v1/download/linux-amd64` or `linux-arm64`, writes the config with
the enrollment token, and starts the agent, which enrolls by itself. The token is one-time
and expires after `AGENT_ENROLLMENT_TTL_S` (30 minutes); fetching `install.sh` does not
consume it, enrolling does. The proxy starts with the first route.

## Quality gates

`make agent-lint` (golangci-lint v2 with gofmt, govet, gosec, errorlint, misspell,
unconvert; `apps/agent/.golangci.yml`), `make agent-test` (`go test` for envelope, ops,
proxy and docker), `make agent-build` (the two static binaries into `apps/agent/bin`).
