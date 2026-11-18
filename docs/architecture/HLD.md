# High-level design

DeployOne is a self-hosted git-push-to-deploy control plane. A team registers its own
servers over SSH, connects a GitHub repository, and every push (or button press) becomes a
real `docker build`, an image in a registry, and a container on the team's server behind a
Traefik proxy that obtains its own ACME certificates. Development and staging release
directly; a production release only ever happens after a second, explicit confirmation by
the person who prepared it, bound to a digest of exactly what will run. This page is the
map: the processes, how each flow moves through them, where state lives, how it is cached,
and how it scales and fails. [LLD.md](LLD.md) goes into the code.

## Processes

| Process | Command | Does | Replicas |
| --- | --- | --- | --- |
| API | `deployone serve` | The dashboard's REST API under `/api/v1`: sign-in, organizations and roles, servers, projects and environments, variables, GitHub, builds, deployments, confirmations, domains, logs (history and WebSockets), the overview, the audit log, the GitHub webhook receiver | Any, stateless |
| Agent gateway | `deployone gateway` | A separate app on its own port, and the only surface server agents talk to (`/agent/v1/*`): enrollment, the install script, agent binary download, heartbeats, the signed operation long-poll, results, runtime log shipping. It carries none of the dashboard routes, and the API carries none of these | Any, stateless |
| Worker | `deployone worker` | Claims queued releases and builds, server setups over SSH, domain routing and certificate checks, and housekeeping (expiry of confirmations and agent operations, dead-worker recovery, offline servers) | Any, safe to run N replicas |
| Build daemon | Docker Engine (`docker:27.5.1-dind` locally, an EC2 build host on AWS) | Runs every `docker build` and `docker push`. Reached only by the worker, over TCP with mutual TLS. The control plane never mounts a Docker socket | One |
| Registry | `registry:2.8.3` locally, ECR on AWS | Holds built images; servers pull them by digest | One |
| Web | Next.js | The dashboard; calls the API through `/api/*` rewrites to `API_INTERNAL_URL` | Any |
| Migrate | `deployone migrate` | Alembic migrations, a one-off container before `api`, `gateway` and `worker` start | One-off |
| Server agent | `deployone-agent run` (Go, on each registered server) | Connects out to the gateway, verifies and runs a fixed allowlist of 11 signed operations against the server's own Docker and Traefik, ships runtime logs | One per server |
| Mock GitHub | `deployone mockgithub` | A local stand-in for github.com (REST endpoints, git over HTTP, signed push webhooks) for the demo and tests; never deployed to AWS | Local only |

One Python package and one image (`infra/docker/server.Dockerfile`) serve the API, the
gateway, the worker, migrate and the mock GitHub; the subcommand picks the role
(`apps/api/src/deployone/cli.py`). The same image build compiles the Go agent for
linux/amd64 and linux/arm64 and ships both binaries inside it, so the agent a server
receives was built from the same commit as the control plane.

Locally, `deploy/compose/compose.yaml` also runs Pebble (Let's Encrypt's ACME test server),
`pebble-challtestsrv` (DNS for its validator), and `vps-1`, a stand-in VPS with SSH and a
stopped Docker daemon that `make demo` registers exactly like a real server.

## Registering a server over SSH, and enrolling its agent (A1, A9, A12)

1. **Create** (`POST /api/v1/servers`, admins). The host is checked at the boundary
   (`core/net.py` `check_host`: one host name or IP, never a link-local or instance metadata
   address). DeployOne generates an Ed25519 SSH key pair, or accepts a pasted private key;
   the private half is sealed (bound to the server id) and never returned, the public half
   and a ready-to-paste `authorized_keys` command are shown. Status `pending`.
2. **Set up** (`POST /api/v1/servers/{id}/setup`). Status `connecting`; the worker is woken.
3. **Worker claims** the server (`FOR UPDATE SKIP LOCKED`, at most two setups per worker) and
   runs `servers/setup.py` over asyncssh: connect, record the host key on first contact and
   pin it afterwards, detect OS, architecture and root or passwordless sudo, install Docker
   if missing (the distribution package on Alpine, Docker's install script elsewhere),
   start it, health-check `docker info`.
4. **Install the agent**: a fresh one-time enrollment token (`d1e_...`, hash stored, previous
   agent credential revoked in the same transaction), the binary and `/etc/deployone/agent.json`
   copied over SFTP, the agent started under systemd, OpenRC, or in the background.
5. **Enroll**. The agent calls `POST /agent/v1/enroll` with the token and receives an agent id,
   an agent secret (`d1a_...`, only its hash is stored) and the installation's Ed25519 public
   signing key, which it pins in `/var/lib/deployone/credentials.json` (0600).
6. **Proxy**. The worker queues `proxy.ensure`; the agent starts Traefik (`d1-proxy`, host
   network, file provider, ACME resolver). The server is `ready`. From here on the control
   plane never needs SSH again.

Every step streams to the server's setup log (`setup:<server id>`, redacted, the enrollment
token never appears) and the log is archived to object storage when the setup ends.

The manual path (A12): `POST /api/v1/servers/{id}/install-command` returns one
`curl -fsSL <gateway>/agent/v1/install.sh?token=... | sh` line that installs Docker if needed
and the agent, which then enrolls the same way.

## A push, to a build, to a release (A2, A5, A6)

1. **Webhook.** GitHub posts `push` to `POST /api/v1/webhooks/github`. Candidate repositories
   are found by `full_name`; the delivery is accepted only if `X-Hub-Signature-256` matches the
   HMAC-SHA256 of the raw body under the secret DeployOne created for that repository
   (constant-time compare). `X-GitHub-Delivery` is deduplicated in Redis for 24 hours.
2. **Queue.** For every environment of that project tracking the pushed branch with
   `auto_deploy` on, a queued `builds` row and a queued `deployments` row are written in one
   transaction, and the worker is woken through its Redis list. Production environments are
   skipped (and reported as `production_not_deployed`): they cannot have `auto_deploy` at all
   (a CHECK constraint), and the webhook code refuses them again explicitly.
3. **Claim.** The worker claims the oldest queued deployment whose environment has nothing
   `building` or `releasing`; a partial unique index makes a second claim for the same
   environment fail, so two workers can never release into one environment at once.
4. **Build.** The build is claimed with a guarded `UPDATE ... WHERE status = 'queued'`, the
   commit is cloned into a throwaway workspace (`git` with `GIT_ASKPASS`, the token never on a
   command line), the Dockerfile and context are checked to stay inside the repository, and
   the build runs on the isolated build daemon over mutual TLS. Output streams line by line
   into `build:<build id>`. The image is pushed as `<registry>/<org>/<project>:b<n>` and the
   pushed manifest digest is recorded. The workspace is deleted, the log archived.
5. **Release** (`deployments/release.py`). The agent pulls the image **by digest**, starts a
   new container next to the live one (its own `d1-*` name, a loopback-only published port,
   `no-new-privileges`), and health-checks it. Only then is the proxy route rewritten to the
   new port and probed through the proxy over HTTPS. Only after that probe succeeds is the
   deployment `live`, the previous one `superseded`, and the previous container stopped.
6. **Failure at any step** (build error, failed start, failed health check, failed probe) marks
   the deployment `failed` with its `failure_stage`; the new container is removed and, if the
   route was already rewritten, it is put back. The live release keeps serving (A6).

## The production two-step confirmation (A3, A11)

1. `POST /api/v1/deployments` (or `/rollback`) on a production environment answers **409
   `confirmation_required`**, for every role, with no override field (the request models
   forbid unknown fields).
2. **Prepare** (`POST /api/v1/confirmations`, admins). The release is described as data
   (`confirmations/payload.py`): image repository, tag and registry digest, commit, project,
   environment, target server (id, name, host), container port and health path, every
   hostname it will answer on, the release it replaces, and the configuration's variable and
   secret names plus a version hash (never values). The digest is SHA-256 over the canonical
   JSON. A one-time token is returned once; only its hash is stored. Nothing reaches a server
   and no deployment exists yet.
3. **Confirm** (`POST /api/v1/confirmations/{id}/begin`). The same person sends the token and
   the digest back. The row is locked; it must be `pending` and unexpired, the caller must be
   its author and still an admin, the token hash and digest must match, and the release is
   described again from current state and must produce the same digest. In one transaction
   the confirmation becomes `executing`, a `<kind>.confirmed` audit entry is written and the
   production deployment is created, bound to the confirmation.
4. **Release.** The worker releases it exactly as above, after its own gate: a production
   deployment whose confirmation is not `executing` for exactly this deployment, environment
   and build is `refused` and nothing runs.
5. **Finish.** The worker records `executed` or `failed` on the confirmation.

Full detail in [confirmations.md](confirmations.md) and [ADR-0002](adr/0002-two-step-confirmation-bound-to-digest.md).

## Rollback (A7)

`POST /api/v1/deployments/{id}/rollback` (deployers, non-production) names an earlier
release of the same environment that was live before (`superseded` or `rolled_back`). A
new deployment of kind `rollback` is queued with that release's build; because the image
is immutable and still in the registry, the release path is identical to a deploy: pull by
digest, start, health-check, re-point the route, probe, then stop the container it
replaced. The release it replaced becomes `rolled_back`. A production rollback goes through
a confirmation of kind `rollback`. Stopped containers of older releases beyond
`RELEASE_KEEP_PREVIOUS` are removed; their images stay in the registry, so rolling back to
them still works.

## Domains and ACME certificates (A4)

1. An environment gets a generated hostname `<environment>-<project>.<base_domain>` when its
   server has a `base_domain` (a wildcard DNS name pointing at the server).
2. `POST /api/v1/domains` attaches a custom hostname (`pending`). Hostnames are unique across
   the whole installation (DNS points a name at one server).
3. The worker's domain sweep rewrites the environment's route with every hostname once the
   environment has a live release (`issuing`). Traefik requests the certificate from
   `ACME_DIRECTORY_URL` over the HTTP-01 challenge on port 80.
4. The worker asks the agent to `tls.probe` the hostname until the proxy serves a certificate
   that is not Traefik's default: the domain is `active`, with issuer, subject, serial and
   validity recorded (`domain.certificate_issued`). No certificate within
   `CERTIFICATE_WAIT_S` marks it `failed` with a DNS and port 80 hint.
5. Active domains are probed again every `DOMAIN_CHECK_INTERVAL_S`. Traefik renews on its own
   schedule; a new serial on the same hostname is recorded as a renewal
   (`domain.certificate_renewed`).

Locally the CA is Pebble (`deploy/compose/acme/`), so the code path is the one production
uses against Let's Encrypt; only `ACME_DIRECTORY_URL` differs. A second Pebble with
20-minute certificates (profile `test`) lets the integration suite observe a real renewal.

## Live logs (A5, A8)

| Stream | Key | Written by |
| --- | --- | --- |
| Build | `d1:logs:build:<build id>` | The worker, line by line from the build daemon's `docker build` and `docker push` output, plus the clone |
| Release | `d1:logs:release:<deployment id>` | The worker, one line per release step, plus the container's last lines on a failed health check |
| Runtime | `d1:logs:runtime:<deployment id>` | The agent follows every managed container's stdout and stderr and ships batches to `POST /agent/v1/logs`; the gateway accepts lines only for deployments on that agent's own server |
| Setup | `d1:logs:setup:<server id>` | The worker during SSH registration |

Every line is redacted before it is appended (`logs/redaction.py`). The dashboard opens
`WS /api/v1/deployments/{id}/logs?kind=build|release|runtime`, which replays the Redis Stream
from its first entry and then follows it with `XREAD BLOCK`; a viewer sees the same stream
the producer writes, while it is written. Build and setup streams are archived gzipped to
object storage (`logs/<kind>/<id>.log.gz`) when they finish, so their history outlives the
Redis TTL; `GET .../logs/history` reads Redis first and the archive after. Release and
runtime streams live in Redis only, for `LOG_STREAM_TTL_S`.

## State

| Store | Holds |
| --- | --- |
| PostgreSQL 16 | Everything durable: users, organizations, memberships, servers and agent credentials (hashes), projects, environments, sealed variables, GitHub connections and repositories (sealed token and webhook secret), builds, deployments, confirmations, agent operations, domains, the append-only audit log, worker heartbeats, the installation signing key (sealed), revoked sessions. It is also the queue: work is a row in a status, claimed by row lock |
| Redis 7 (required) | Wake-up lists for the worker, agents and operation results; live log streams; webhook delivery deduplication; rate-limit counters; the dashboard and GitHub response caches. Nothing in Redis is the only copy of durable state |
| Object storage (S3, or local disk with `STORAGE=local`) | Archived build and setup logs. Rows keep only the object key |
| KMS (or a local key, `KEY_MODE=local`) | Seals every secret DeployOne stores, bound to its record |
| Registry (registry:2, or ECR) | Built images, pulled by digest |
| Each server | Its containers, Traefik's route files and `acme.json`, the agent's credentials |

## Caching

Every cache below degrades to a live read on a miss or a cache outage (counted in
`deployone_dependency_errors_total`); none is needed for correctness.

| What | Where | Key | TTL | Invalidation |
| --- | --- | --- | --- | --- |
| Overview counts and the 14-day series | Redis (`core/kv.py`) | `d1:dash:<org id>` | `DASHBOARD_CACHE_TTL_S`, 15s | Deleted explicitly whenever a release finishes live or failed (`deployments/release.py` calls `dashboard.service.invalidate`), plus TTL for everything else (servers, domains, confirmations). The recent deployments list on the same page is never cached: it is one indexed query |
| GitHub repository picker | Redis | `d1:gh:repos:<org id>` | `GITHUB_CACHE_TTL_S`, 60s | Deleted when the organization connects or disconnects GitHub |
| Installation signing key (opened) | In-process (`Container.extras`) | `agent_signer` | Process lifetime | None needed: the key is created once and never rotated in 0.1.0 |
| Redactor per deployment (secret values for runtime logs) | In-process, gateway | deployment id | 30s, whole map cleared past 2,000 entries | Time only. A deployment's secret values are fixed for its lifetime (a changed secret only reaches a container through a new release, which has a new id) |
| ACME CA bundle file | In-process `lru_cache` | file path | Process lifetime | Restart |
| Settings | In-process `lru_cache` | none | Process lifetime | Restart |
| Webhook deliveries (idempotency, not a cache) | Redis | `d1:webhook:<delivery id>` | 24 hours | Never: a redelivery inside the window answers `duplicate` |
| Live log streams | Redis Streams | `d1:logs:<kind>:<id>` | `LOG_STREAM_TTL_S`, 7 days; capped at `LOG_STREAM_MAX_LINES` (runtime: `RUNTIME_LOG_MAX_LINES`) | Append-only. Build and setup are archived to object storage on completion |
| API responses | HTTP | n/a | n/a | Every `/api/*` response carries `Cache-Control: no-store` (they carry configuration and logs) |
| Web data | TanStack Query in the browser | `["o", orgId, ...]` (`apps/web/src/lib/query-keys.ts`) | `staleTime`: live 2s, list 10s, detail 10s, config 60s, static 300s; things in motion also poll (1.5s to 3s while a release, setup or certificate is moving) | Mutations invalidate exactly the keys they touch; switching organization drops `["o", orgId]` |

The overview is the one expensive read (eight aggregate queries per organization), so it
is cached briefly and dropped the moment a release changes it. The GitHub picker cache is
longer because it saves a GitHub API round trip that rarely changes inside a minute.

## Scaling and failure

- **API and gateway are stateless.** Run as many replicas as needed behind the load balancer.
  A gateway long-poll holds one connection per agent for up to `AGENT_POLL_WAIT_S` (25s), and
  re-checks Postgres at least every 5 seconds while it waits.
- **Workers coordinate only through Postgres.** Releases are claimed with
  `FOR UPDATE SKIP LOCKED` plus the one-active-per-environment partial unique index, builds
  with a guarded `UPDATE`, setups with `SKIP LOCKED`, agent operations with `SKIP LOCKED` at
  delivery. Redis wake-ups only shorten the wait; a lost wake-up costs at most one
  `WORKER_POLL_INTERVAL_S` (2s), never a job.
- **The route lock.** Writes to an environment's proxy route (a release and a domain change)
  are serialized with a Postgres advisory lock (`route:<environment id>`), and whoever holds
  it reads the live release at that moment, so a route never points at a stale release.
- **Redis down.** Wake-ups fall back to polling, caches miss, rate limits fail open (the
  per-account login lockout lives in Postgres and still applies), live log appends fail and
  are lost for that window. `/readyz` reports it.
- **A server or agent down.** Its operations expire after their TTL and the release fails at
  that step; other servers are unaffected. A server with no heartbeat for
  `AGENT_OFFLINE_AFTER_S` (60s) is marked `offline`, and back to `ready` on the next heartbeat.
- **A worker dies mid-release.** Housekeeping fails releases and builds older than
  `BUILD_TIMEOUT_S + RELEASE_HEALTH_TIMEOUT_S + 900s`, and setups older than three times
  `SSH_COMMAND_TIMEOUT_S`. The previous release was never touched before the new one was
  proven, so it keeps serving. On SIGTERM a worker stops claiming and waits up to 120s for
  running work.
- **GitHub down.** Webhooks cannot arrive and builds cannot clone; nothing already running
  is affected.
- **The build daemon down.** Builds fail at the `builder` stage; releases of existing images
  (rollbacks, promotions of a built image to production) still work.

## Security boundaries

Covered in full in [security.md](security.md) and [threat-model.md](threat-model.md): the
outbound-only agent with an 11-operation allowlist and Ed25519-signed envelopes (A9,
[agent.md](agent.md)), the two-step production confirmation with no override (A3), builds on
an isolated daemon behind mutual TLS, every stored secret sealed with its record bound into
the encryption context and redacted from every log (A8), tenant isolation in the repository
layer (A10), viewer, deployer, admin roles (A11), signed webhooks, a production boot guard,
and an audit log that a database trigger keeps append-only.
