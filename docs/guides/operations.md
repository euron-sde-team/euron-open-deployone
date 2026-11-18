# Operations

## Health and readiness

Both the API and the agent gateway serve:

- `GET /healthz`: the process is up.
- `GET /readyz`: Postgres and Redis are reachable (503 otherwise).
- `GET /metrics`: Prometheus metrics. On AWS the load balancer answers 404 for `/metrics`
  except from `metrics_allowed_cidrs`.

The worker serves `/metrics` on `WORKER_METRICS_PORT` (9464), which is also its Compose
health check. Point liveness probes at `/healthz` and readiness at `/readyz`: restarting a
process failing `/healthz` is safe; one failing `/readyz` usually just has a dependency
briefly down. `GET /api/v1/system` (instance administrators, **Admin, System** in the
dashboard) shows each worker's heartbeat and whether it is alive, whether the build daemon
answers, the storage and key modes, and instance-wide counts.

## Metrics

| Metric | Labels | Meaning |
| --- | --- | --- |
| `deployone_http_requests_total`, `deployone_http_request_seconds` | method, route template, status | Every request (route templates, never raw paths) |
| `deployone_builds_total`, `deployone_build_seconds` | trigger, status | Clone, build and push |
| `deployone_releases_total`, `deployone_release_seconds` | environment kind, kind, outcome | Releases: `live`, `failed`, `refused` |
| `deployone_confirmations_total` | kind, stage | `requested`, `confirmed`, `rejected`, `executed`, `failed`, `cancelled`, `expired` |
| `deployone_agent_requests_total` | endpoint, outcome | Gateway calls, including `unauthenticated` and refused enrollments |
| `deployone_agent_jobs_total`, `deployone_agent_job_seconds` | op, outcome | Operations sent to agents and the time to their result (`timeout` when the worker gave up) |
| `deployone_log_lines_total`, `deployone_log_redactions_total` | kind | Lines streamed, and secret values replaced in them |
| `deployone_server_setups_total` | outcome | SSH registrations: `ready` or the failure code (`ssh_auth_failed`, `host_key_changed`, `agent_not_enrolled`, ...) |
| `deployone_webhooks_total` | event, outcome | `ok`, `bad_signature`, `duplicate`, `ignored` |
| `deployone_certificate_checks_total` | outcome | `ok`, `renewed`, `not_issued`, `probe_failed` |
| `deployone_cache_requests_total` | cache, result | `hit`, `miss`, `error` for `dashboard` and `github` |
| `deployone_dependency_errors_total` | dependency, operation | Redis, cache, GitHub failures the code tolerated |
| `deployone_audit_entries_total` | group | Audit entries by action prefix |
| `deployone_worker_ticks_total` | outcome | Worker loop iterations, `ok` or `error` |

On AWS the `observability` module also turns the worker's structured log lines into
CloudWatch metrics and alarms: failed releases, failed builds, worker errors, and refused
production releases. A refused production release means a deployment row reached the worker
without an executing confirmation; it never runs, and the alarm should never fire.

## Logs

Structured JSON, one line per request with a request id (`X-Request-Id` is echoed or
generated), and one line per worker event (`release finished` with its outcome, `build
finished`, `server setup finished`, `housekeeping`). Locally:

```sh
make logs SERVICE=worker     # or api, gateway, web, builder, registry, vps-1, mock-github, pebble, migrate, terraform, floci
make ps                      # stack status
```

On a server, the agent logs to the journal (`journalctl -u deployone-agent`) under systemd,
or to `/var/log/deployone-agent.log` otherwise; Traefik's logs are the `d1-proxy` container's.

## Day to day

- **A release failed.** Open the deployment: the steps list shows each agent operation and
  its error; the release log has the step that failed and, for a failed health check, the
  container's last lines. The previous release kept serving. Fix and deploy again.
- **A server shows offline.** Its agent has not sent a heartbeat for `AGENT_OFFLINE_AFTER_S`.
  Check the agent on the server; it reconnects by itself, and the server returns to `ready`.
  If its credential was revoked (the server was registered again elsewhere), the agent exits
  with "no longer accepts this agent's credential": run **Run setup again**.
- **A domain is failed.** DNS does not point at the server, or port 80 is not reachable for
  the HTTP-01 challenge. Fix DNS, then detach and attach the domain again.
- **A production release is waiting.** **Approvals** shows it; only the person who prepared
  it can confirm it, and it expires after `CONFIRMATION_TTL_S`.
- **Re-registering a server** (a rebuilt host): remove it and register it again. A changed SSH
  host key is refused on purpose.

## Housekeeping (automatic)

Every 30 seconds each worker: expires pending confirmations past their TTL; expires
undelivered agent operations and drops their sealed parts; fails server setups older than
three times `SSH_COMMAND_TIMEOUT_S`; fails releases and builds still active after
`BUILD_TIMEOUT_S + RELEASE_HEALTH_TIMEOUT_S + 900s` (their worker died); marks silent servers
`offline`. On each server, stopped containers of earlier releases beyond
`RELEASE_KEEP_PREVIOUS` are removed after every successful release.

Not automatic in 0.1.0: removing old application images from the registry (on AWS the ECR
lifecycle policy covers only the control plane's own `api` and `web` repositories) and from
servers' local Docker image stores. The AWS build host prunes its own build cache and images
hourly (`prune_hours`).

## Stopping the stack

```sh
make down
```

Stops every container **and deletes the stack's data volumes**: Postgres, objects, work, the
registry, the build daemon's certificates and data, the mock GitHub, both stand-in servers'
Docker, Floci and the Terraform state. Only the Terraform provider plugin cache and the Go
build caches survive, so the next `make up` does not download them again.

## Rotating secrets

- `SESSION_SECRET`: rotating it signs everyone out at once.
- `LOCAL_MASTER_KEY` (with `KEY_MODE=local`): every sealed value (variables, SSH keys, GitHub
  tokens, webhook secrets, the agent signing key) would have to be re-sealed; 0.1.0 ships no
  re-seal command, so treat it as a planned, scripted migration. With `KEY_MODE=kms`, KMS
  rotates the key material itself (the `kms` module enables yearly rotation) and stored
  ciphertext stays valid.
- The GitHub token: connect GitHub again in **Settings, GitHub** with a new token.
- A server's SSH key: register the server again (a new key pair; authorize it on the server).
- The agent signing key: not rotatable in 0.1.0 without re-enrolling every agent.
- The build host's TLS certificates (AWS): re-apply the `builder` module with new
  certificates and replace the instance.

## Scaling

The API and the gateway are stateless; run as many replicas as you need. Agents hold one
long-poll each against the gateway, so size gateway replicas by the number of servers. Workers
coordinate only through Postgres and are safe to run as several replicas; each runs up to
`BUILD_CONCURRENCY` builds and releases and two server setups at once, and the build host is
shared, so add worker replicas together with build host capacity. Size `DB_POOL_SIZE` and
`DB_MAX_OVERFLOW` so that `(api + gateway + worker + migrate tasks) x (pool + overflow)` stays
under the database's `max_connections` (the AWS environments set 5 + 5 in `aws-dev` and
10 + 10 in `aws-prod`).

## Known 0.1.0 operational limitations

- One build host per installation; builds queue behind `BUILD_CONCURRENCY` per worker.
- Release and runtime logs live only in Redis for `LOG_STREAM_TTL_S`; build and setup logs are
  archived to object storage.
- No notifications beyond metrics and CloudWatch alarms (Slack and Discord are Roadmap).
- One server per environment; multi-server distribution and blue-green or canary strategies
  are Roadmap.
