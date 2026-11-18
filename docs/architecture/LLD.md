# Low-level design

How [HLD.md](HLD.md)'s processes are built: the package layout, the layering rules, how
work is queued and claimed, the release and confirmation state machines, the agent's
signed job envelope, the route lock, log streams and redaction, and where each acceptance
criterion lives in the code.

## Package layout

`apps/api/src/deployone/`, one package per bounded domain, 119 Python source files:

```
core/            config.py (Settings and the production guard), db.py, scope.py (tenant
                 isolation), sealing.py, storage.py, kv.py, limiter.py, queue.py (wake-ups),
                 locks.py (advisory locks), security.py, net.py, errors.py, middleware.py,
                 metrics.py, logs.py, tracing.py, aws.py, container.py, deps.py, schemas.py
auth/            sign-in, lockout, sessions, revoked sessions, CSRF header rule
orgs/            users, organizations, memberships, access.py (roles, 404 for strangers)
servers/         servers and agent credentials, repository.py, setup.py (SSH registration),
                 ssh.py (asyncssh), scripts.py (every shell line DeployOne runs on a server)
agents/          agent_jobs, schemas.py (per-operation parameter models), service.py
                 (enqueue, wait, claim, envelope, complete), signing.py (Ed25519), proxy.py
gateway/         app.py (the agent gateway app factory), router.py (/agent/v1/*)
github/          the sealed token, repositories, client.py, webhooks.py (HMAC, dedup)
projects/        projects and environments (kind, branch, server, port, health path)
variables/       sealed variables and secrets, resolve(), config_version()
builds/          builds, git.py (clone), builder.py (the build daemon over mutual TLS)
deployments/     deployments, service.py (request, rollback, history), release.py (worker)
confirmations/   the two-step production gate: payload.py (describe, digest), service.py
domains/         custom domains, routing and certificate sweep
logs/            streams.py (Redis Streams, archive), redaction.py, router.py (WebSockets)
dashboard/       the overview aggregates (cached)
audit/           the one write path for the append-only audit log
system/          /healthz, /readyz, /metrics, /api/v1/meta, /api/v1/system, heartbeats, keys
demo/            `deployone seed`: Northwind Labs, built for real
mockgithub/      the local GitHub stand-in (REST, git over HTTP, signed webhooks)
migrations/      Alembic environment and versions
main.py          create_app(): the dashboard API
worker.py        the build and release worker loop
cli.py           serve, gateway, worker, migrate, revision, create-admin, seed, openapi, mockgithub
```

`apps/agent/` is the Go agent (module `github.com/euron-sde-team/euron-open-deployone/apps/agent`,
Go 1.24, standard library only): `cmd/deployone-agent`, and `internal/{agent, envelope,
gateway, ops, docker, proxy, probe, logship}`. See [agent.md](agent.md).

## Layering

Routers do HTTP only: parse, resolve the caller (`orgs/access.py`), call the service, shape
the response. Services hold the rules and call repositories and other domains' services.
Every tenant table is read and written through a `ScopedRepository` (`core/scope.py`), built
for one `OrgScope`:

- `select()` always adds `org_id = <scope>`; `get()` is a scoped select, never `session.get`;
- `add()` stamps `org_id` and raises `CrossTenantWriteError` for a row stamped with another
  organization; `delete()` refuses one too.

A route on a single resource (`/api/v1/servers/{id}`) resolves its organization with
`locate_org` (the one deliberate unscoped read, one column), checks the caller's membership
in it (`Caller.for_row`), and only then loads the row through the scoped repository. An id
in an organization the caller is not in answers 404, never 403.
`tests/unit/system/test_cli_and_openapi.py` asserts every tenant table carries a mandatory
`org_id`.

The few cross-tenant reads are explicit and narrow: the gateway's agent credential lookups
(by a hash only the agent holds the preimage of), the webhook's candidate lookup by
repository name (acted on only for the repository whose secret verifies), and the worker's
claim and housekeeping queries (which only move rows between statuses and then process each
row under its own `OrgScope`).

## Queue and claims

Postgres is the queue; Redis only carries the signal that a row is waiting
([ADR-0004](adr/0004-postgres-claims-redis-wake-lists.md)).

| Work | Queued as | Claimed by | Guarantee |
| --- | --- | --- | --- |
| Release | `deployments.status = 'queued'` | `release.claim_next`: up to 20 oldest `FOR UPDATE SKIP LOCKED`, then per row a savepoint `UPDATE ... SET status = 'building' WHERE status = 'queued'` | The partial unique index `uq_deployments_one_active_per_environment` (`environment_id WHERE status IN ('building', 'releasing')`) makes a second claim in the same environment fail; it is skipped |
| Standalone build | `builds.status = 'queued'`, no queued or active deployment waiting on it, older than 2s | `builds.claim`: `UPDATE ... SET status = 'cloning' WHERE status = 'queued'` | One row update wins; a release that needs a build another worker is running waits for it (`wait_finished`) |
| Server setup | `servers.status = 'connecting'`, `setup_claimed_by IS NULL` | `servers.repository.claim_setup`: `FOR UPDATE SKIP LOCKED` | At most two setups per worker |
| Agent operation | `agent_jobs.status = 'queued'`, unexpired | Gateway `agents.claim_next` for the calling agent's own server: `FOR UPDATE SKIP LOCKED`, marked `delivered` | Two long-polls of one agent never receive the same operation; only a delivered operation of that server can complete, once |

Wake-ups (`core/queue.py`) are Redis lists: `LPUSH` plus `LTRIM 0 15` plus `EXPIRE`, consumed
with `BLPOP`. Channels: `d1:wake:worker`, `d1:wake:agent:<server id>`,
`d1:done:job:<job id>`. Every waiter also times out and re-reads Postgres, so a lost signal
costs one poll interval. Concurrency per worker: `BUILD_CONCURRENCY` (default 2) releases and
builds, and two setups.

## Release state machine

```
                 claim                build ok             health + route + probe ok
   queued ──────────────▶ building ──────────▶ releasing ──────────────────────────▶ live
     │                       │                    │                                   │
     │ production gate fails │ build fails        │ pull/start/health/route/probe     │ a newer release goes live
     ▼                       ▼                    ▼ fails                             ▼
   refused                 failed               failed                    superseded (deploy)
                                                                          rolled_back (replaced by a rollback)
```

Statuses are a CHECK constraint (`ck_deployments_status`). `failure_stage` records where a
failure happened: `build`, `server`, `pull`, `start`, `health`, `route`, `internal`. The
order inside `Release.run` (`deployments/release.py`) is what makes A6 hold:

1. Production gate (`_production_gate`): the deployment's confirmation must exist, be
   `executing`, and name exactly this deployment, environment and build. Otherwise `refused`,
   audited as `deployment.refused`, and nothing else runs.
2. `_ensure_build`: run the build if queued, wait for it if another worker has it; a failed
   build fails the deployment before any server is contacted.
3. The server must be `ready`. `image.pull` by digest (registry credentials, when any, travel
   sealed). `container.run` with a fresh `d1-<project>-<env>-<n>` name on a loopback port,
   plain variables in the params and secret variables sealed. `container.health` until the
   health path answers below 400 or `RELEASE_HEALTH_TIMEOUT_S` passes; on failure the new
   container is removed and the container's last 30 log lines go to the release log.
4. If the environment has hostnames: take the route lock, re-read the hostnames, `proxy.route`
   to the new port, `proxy.probe` over HTTPS through the proxy. A failed probe restores the
   previous route (or unroutes when there was none) and removes the new container.
5. Live: stop the previous container, prune stopped containers beyond
   `RELEASE_KEEP_PREVIOUS`, then `_finish` locks the deployment and environment rows, marks
   this one `live`, the previous `superseded` or `rolled_back`, sets
   `environments.current_deployment_id`, moves the environment's `pending` and `failed`
   domains to `issuing`, writes `deployment.<status>`, and calls `confirmations.finish`. The
   route lock is released only after this commit, so a domain change cannot write a route
   from a release that is not yet recorded live.

## Confirmation state machine

```
             begin (author, token, digest, still admin, re-described digest equal)
   pending ───────────────────────────────────────────────────────────────▶ executing ──▶ executed
     │  │                                                                          └────▶ failed
     │  └── cancel (author or an admin) ──▶ cancelled
     └───── past expires_at (begin, or the worker's sweep) ──▶ expired
```

Every rejected `begin` leaves the row `pending` (except an expired one, which becomes
`expired`) and writes `<kind>.confirmation_rejected` with the reason: `expired`,
`different_person`, `wrong_token`, `digest_mismatch`, `not_admin`, `release_changed`. A
`begin` on anything not `pending` answers 409 `confirmation_used`. Details in
[confirmations.md](confirmations.md).

## Agent job envelope and signing (A9)

`agents.service.enqueue` validates the operation against its Pydantic parameter model
(`agents/schemas.py`, `extra="forbid"`, narrow patterns) with the secret parts merged in,
then stores only the non-secret `params`; the secret parts (registry credentials, secret
environment values) are sealed into `sealed_secrets` with context `agent_job:<job id>`.

At delivery the gateway opens the sealed parts, merges them, and signs:

```json
{
  "payload":   "<base64 of the JSON below>",
  "signature": "<base64 Ed25519 signature over the exact payload bytes>",
  "key":       "<base64 public key>"
}
payload = {"id", "server_id", "op", "params", "issued_at", "expires_at"}
```

The signature covers the exact bytes the agent parses, so no canonical JSON agreement
between Python and Go is needed. The installation key (`agents/signing.py`) is created once
(`INSERT ... ON CONFLICT DO NOTHING`, read back), its private half sealed with context
`system_key:agent-signing`, its public half pinned by every agent at enrollment. The agent
ignores the envelope's `key` field and verifies against the pinned key, then checks
`server_id`, expiry, and a 24-hour replay set of seen job ids before parsing parameters
strictly (`DisallowUnknownFields`). On `complete`, `sealed_secrets` is set to NULL: nothing
secret outlives delivery. Housekeeping expires undelivered operations and drops their sealed
parts too.

## The route advisory lock

`core/locks.py` hashes `route:<environment id>` to a signed 64-bit key and holds
`pg_advisory_lock` on a dedicated connection (with `lock_timeout`, default 300s). Two writers
contend for an environment's route: a release (from the moment it touches the proxy until
it is recorded live or failed) and `domains.reroute` (attach, detach, the domain sweep).
Whoever holds the lock reads the environment's live release and hostnames at that moment, so
the route file always reflects what is live now. On the server side, `proxy.Manager.Write`
writes the route file atomically (temp file, rename) and removes any other route file that
claims one of the same hostnames.

## Log streams and redaction (A5, A8)

`logs/streams.py` appends to Redis Streams with `XADD ... MAXLEN ~ n` in one pipeline, each
entry `{t: unix ms, s: stdout|stderr|system, m: text}`, lines capped at 8,000 characters, the
key's TTL refreshed on every append. A separate `...:done` key marks a finished stream. The
WebSocket handler (`logs/router.py`) checks the `Origin` against `CORS_ORIGINS` and
`PUBLIC_URL`, authenticates the session cookie or bearer token (revocation and
`session_version` included), checks membership of the row's organization (close codes 4401,
4403, 4404), then replays from `0-0` and follows with `XREAD BLOCK 2000`, sending `ping`
frames while idle. A build, release or setup stream ends with `done` after draining the tail;
runtime streams follow until the client leaves. If the stream has expired and an archive
exists, the archive is replayed instead.

`logs/redaction.py`'s `Redactor` is built per stream from the plaintext values that could
appear in it, longest first, each replaced with `[secret:NAME]`:

| Stream | Literal values | Patterns (always) |
| --- | --- | --- |
| Build | The GitHub token used for the clone, the registry password | `d1a_`/`d1e_` credentials, GitHub token shapes (`ghp_`, `github_pat_`, ...), `user:password@` in URLs |
| Release | The environment's secret values | same |
| Runtime | The deployment environment's secret values (gateway, cached 30s per deployment) | same |
| Setup | The enrollment token | same |

Secrets shorter than six characters are refused at the API (`secret_too_short`) because they
cannot be redacted reliably. Matching is literal; see [security.md](security.md) for what that
does not catch.

## Where each acceptance criterion lives

| AC | Enforced in |
| --- | --- |
| A1 register over SSH, Docker installed and checked | `servers/setup.py`, `servers/ssh.py`, `servers/scripts.py` |
| A2 real clone, build, run | `builds/git.py`, `builds/builder.py`, `builds/service.py`, `deployments/release.py` |
| A3 two-step production confirmation, no override | `confirmations/service.py`, `confirmations/payload.py`, `deployments/service.py` (`refuse_production`), `deployments/release.py` (`_production_gate`), `github/webhooks.py`, `ck_environments_no_auto_deploy_to_production` |
| A4 real ACME certificate, renewed | `domains/service.py`, `apps/agent/internal/proxy`, `apps/agent/internal/probe` |
| A5 live build and runtime logs | `logs/streams.py`, `logs/router.py`, `apps/agent/internal/logship`, `gateway/router.py` (`/logs`) |
| A6 a failure never replaces the live release | `deployments/release.py` (order of steps, `_restore_route`, `_remove`), `uq_deployments_one_active_per_environment` |
| A7 real rollback | `deployments/service.py` (`rollback`, `rollback_target`), `deployments/release.py` |
| A8 secrets sealed, redacted | `core/sealing.py`, `variables/service.py`, `logs/redaction.py`, `agents/service.py` (`sealed_secrets`) |
| A9 narrowly scoped, authenticated agent operations | `agents/models.py` `OPS`, `agents/schemas.py`, `agents/signing.py`, `gateway/router.py`, `apps/agent/internal/envelope`, `apps/agent/internal/ops` |
| A10 structural tenant isolation | `core/scope.py`, every `*Repository(ScopedRepository)` |
| A11 roles | `orgs/access.py` (`ROLE_RANK`, `Member.require`), `confirmations/service.py` (admin, author only) |
| A12 no paid dependency, one-line agent install | `servers/service.py` (`install_command`), `gateway/router.py` (`install.sh`, `download`), `deploy/compose/` |
| A13 the demo deploys for real | `demo/seed.py` |
