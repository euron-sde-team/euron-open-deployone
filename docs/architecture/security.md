# Security

DeployOne holds the keys to a team's servers (SSH keys, an agent on every host), its
source code (a GitHub token), and its production secrets. The design goal is that no single
mistake, leaked id or compromised component turns into "run anything anywhere".

## Production releases need a second, explicit human step (A3)

A production environment can only receive a release through the two-step confirmation:

- `POST /api/v1/deployments` and `POST /api/v1/deployments/{id}/rollback` answer 409
  `confirmation_required` for a production environment, for every role, before any role
  check (`deployments/service.py` `refuse_production`). Request models use
  `extra="forbid"`, so there is no `force` or `skip` field to send.
- A webhook never releases to production: production environments cannot have
  `auto_deploy` (`ck_environments_no_auto_deploy_to_production`, a database CHECK, plus the
  API refusing it), and `github/webhooks.py` skips production environments explicitly.
- `POST /api/v1/confirmations` (admins) describes exactly what will run and returns a
  one-time token (only its SHA-256 is stored) and a digest of the payload.
- `POST /api/v1/confirmations/{id}/begin` must come from the **same person**, still an admin,
  with the matching token and digest, before expiry (`CONFIRMATION_TTL_S`, default 900s),
  while the release described again from current state still produces the same digest.
  The row is locked, so a double submit runs once.
- The worker refuses (`refused`) a production deployment whose confirmation is not
  `executing` for exactly that deployment, environment and build, so a row inserted by some
  other path still never runs.

There is no override: no setting, header, role or field skips a step. An instance
administrator confirms their own release like anyone else and cannot confirm someone
else's. See [confirmations.md](confirmations.md) and
[ADR-0002](adr/0002-two-step-confirmation-bound-to-digest.md).

## Tenants and roles (A10, A11)

Isolation is structural (`core/scope.py`): every tenant table has a `NOT NULL org_id`, and
every read and write goes through a `ScopedRepository` whose `select()` always filters on
the caller's organization and whose `add()` refuses a row stamped with another one
(`CrossTenantWriteError`). A route on one resource first learns which organization the id
belongs to (one column), checks membership there, then loads the row through the scoped
repository. An id in an organization the caller does not belong to answers **404**, never
403, so its existence does not leak. The same applies to WebSocket log streams (close code
4404).

Roles (`orgs/access.py`), lowest to highest:

| Role | Can |
| --- | --- |
| `viewer` | See servers, projects, builds, deployments, logs, domains, and variable names (never secret values) |
| `deployer` | Also build, deploy and roll back non-production environments, edit their variables and secrets, attach domains to them |
| `admin` | Everything: register and set up servers, issue install commands, connect GitHub and repositories, create projects and environments, manage members, read the audit log, edit production variables and domains, and the only role that can prepare and confirm a production release |

Instance administrators (`users.role = 'admin'`, created with `deployone create-admin`) act
as admins of every organization, and see `GET /api/v1/system`.

## Sealed secrets (A8)

Everything secret that DeployOne stores is sealed (`core/sealing.py`) with the record it
belongs to bound into the sealing context, so a sealed value copied onto another row does
not open:

| Value | Context |
| --- | --- |
| Environment variable (every value, plain ones included) | `env_var:<id>:<environment id>:<key>` |
| Server SSH private key | `server_ssh_key:<server id>` |
| GitHub token | `github_token:<org id>` |
| Repository webhook secret | `webhook_secret:<repository id>` |
| Secret parts of an agent operation | `agent_job:<job id>` (and dropped on completion or expiry) |
| Agent signing key | `system_key:agent-signing` |

`KEY_MODE=local` uses AES-256-GCM with a key derived from `LOCAL_MASTER_KEY` and the context
as associated data. `KEY_MODE=kms` calls AWS KMS Encrypt and Decrypt with
`EncryptionContext={"deployone:record": <context>}` (Floci locally, the `kms` module on AWS).
Secret values are never returned by the API (`value: null` for secrets); the GitHub token
shows only its last four characters; SSH private keys are never returned.

Secrets reach a container only at run time: they travel sealed inside the agent operation,
are opened at delivery inside the signed envelope, and are passed as container environment
variables. They are never build arguments (`ck_environment_variables_secret_not_build`), so
they are never baked into image history. Only plain variables marked `build_time` become
`--build-arg`s.

## Redaction (A8)

Every log line is redacted before it is stored or streamed (`logs/redaction.py`): literal
occurrences of the stream's secret values become `[secret:NAME]`, and credential shapes
DeployOne issues or handles (`d1a_` agent secrets, `d1e_` enrollment tokens, GitHub tokens,
`user:password@` in URLs) are replaced whoever printed them. Secrets shorter than six
characters are refused so redaction stays reliable. Redaction counts are exported as
`deployone_log_redactions_total`.

**Limit:** matching is literal. An application that prints a secret transformed (base64,
reversed, split across lines, partially) is not caught.

## The agent: outbound only, signed, allowlisted (A9)

- **No listening port.** The agent only connects out to the gateway over HTTPS
  (`AGENT_GATEWAY_URL`, must be `https://` in production). Nothing connects to an agent.
- **Enrollment.** A one-time enrollment token (`d1e_`, hash stored, `AGENT_ENROLLMENT_TTL_S`,
  default 30 minutes, rate-limited per IP by `ENROLL_RPM_PER_IP`) is traded once for an agent
  id and secret (`d1a_`, hash stored) and the installation's public signing key. Re-registering
  a server revokes the previous credential in the same transaction.
- **Authentication.** Every gateway call but enrollment, the install script and the binary
  download carries `Authorization: Bearer d1a_...` plus `X-DeployOne-Agent: <agent id>`; it
  resolves to exactly one server. An agent can only receive operations queued for its own
  server, only complete operations delivered to it, and only ship logs for deployments on
  its own server.
- **Signed jobs.** Every operation is an Ed25519-signed envelope over the exact payload bytes;
  the agent verifies against the key it pinned at enrollment, checks the target server id,
  the expiry and a replay set, then parses parameters strictly. Someone who can reach the
  agent's connection, or write `agent_jobs` rows, still cannot make it run anything without
  the sealed private key.
- **Allowlist.** Exactly 11 operations, the same list in Python (`agents/models.py` `OPS`,
  also a database CHECK) and Go (`internal/ops.Allowed`), compared by a unit test. No shell,
  no generic command. Containers are only ever named `d1-*`, labelled
  `one.deployone.managed`, never privileged, `no-new-privileges`, published on loopback
  only, and only from the configured registries. See [agent.md](agent.md).

## The isolated build daemon

Builds run arbitrary Dockerfiles from a repository, so they never run on the control plane:
the worker talks to a separate Docker Engine over TCP with **mutual TLS**
(`BUILDER_DOCKER_HOST`, client certificate from `BUILDER_CERT_DIR` or `BUILDER_*_PEM`). No
control plane container mounts a Docker socket. Locally it is its own `docker:dind`
container generating its own CA; on AWS it is an EC2 host in a private subnet
(`infra/terraform/modules/builder`): no public IP, ingress on 2376 only from the worker's
security group, egress HTTPS only, IMDSv2 only, encrypted volume, no SSH (SSM for
operators), certificates from a private CA generated by Terraform. The clone token is given
to `git` through `GIT_ASKPASS` and never appears on a command line, in a remote URL or in
the workspace's git config. Dockerfile and context paths must stay inside the cloned
repository. See [ADR-0003](adr/0003-isolated-build-daemon-mutual-tls.md).

## SSH to servers

Keys are Ed25519, generated by DeployOne (only the public half is shown) or pasted
(unencrypted OpenSSH or PEM; passphrases are not supported in 0.1.0). The host key is
recorded on first contact and every later connection trusts exactly that key, refusing a
changed one before authenticating (`host_key_changed`). Only public-key auth is used:
password and keyboard-interactive auth are off, and no local SSH agent is consulted. Every command DeployOne runs lives in
`servers/scripts.py`, built only from validated server-side values, never request text. The
host is checked at the boundary (`core/net.py` `check_host`): one name or address, never a
link-local or instance metadata address in any numeric spelling.

## GitHub webhooks

`POST /api/v1/webhooks/github` accepts a delivery only if `X-Hub-Signature-256` is the
HMAC-SHA256 of the raw body under the per-repository secret DeployOne generated
(`secrets.token_urlsafe(32)`, sealed), compared in constant time. When several
organizations connect the same repository, only the one whose secret verifies is acted on.
Deliveries are deduplicated by `X-GitHub-Delivery` for 24 hours and rate-limited per source
IP (`WEBHOOK_RPM`). The body limit is raised to 25 MB for this path only.

## Sessions and requests

Argon2 password hashing (unknown emails cost the same time as known ones). Five failed
sign-ins lock an account for 15 minutes (counted atomically in Postgres). Sessions are
HS256 JWTs (`SESSION_SECRET`, audience `deployone-dashboard`, `SESSION_TTL_HOURS`) carrying a
`session_version` (bumped on password change, ending every other session) and a `jti`
(`revoked_sessions` on sign-out). The dashboard uses an HttpOnly `d1_session` cookie, and
every cookie-authenticated change must carry `X-D1-CSRF: 1`, which a cross-site request
cannot add without a CORS preflight the allowlist refuses. Request bodies are capped
(`MAX_BODY_BYTES`, checked on `Content-Length` and while streaming). Every response carries
`X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
`Cross-Origin-Opener-Policy` and `Permissions-Policy`; every `/api/*` response is `no-store`.
Errors are always `{"error": {"code", "message", "details"}}`, never a stack trace, and the
database engine never echoes bound parameters into an error.

Rate limits (Redis sliding window, fail open when Redis is down):

| Route | Limit | Setting |
| --- | --- | --- |
| `POST /api/v1/auth/login` | per IP | `LOGIN_RPM_PER_IP`, 20/min |
| `POST /api/v1/webhooks/github` | per IP | `WEBHOOK_RPM`, 600/min |
| `POST /agent/v1/enroll` | per IP | `ENROLL_RPM_PER_IP`, 30/min |

## Audit

`audit/service.py` `record()` is the one write path; every entry is added to the caller's
session and commits in the same transaction as the change it describes. A production
release writes `deploy.requested` (prepared), `deploy.confirmed` (committed together with the
deployment row, before the worker can start it), `deployment.live` or `deployment.failed`,
and `deploy.executed` or `deploy.failed`; rejected attempts write
`deploy.confirmation_rejected` with the reason. A database trigger
(`audit_logs_no_change`) refuses every `UPDATE` and `DELETE` on `audit_logs`, so history
cannot be rewritten through DeployOne or with a SQL prompt short of dropping the trigger.

## Production boot guard

`Settings.guard()` runs at startup when `ENVIRONMENT=production` and refuses to boot,
listing every problem at once (`Settings.problems()`), with any of:

- `SESSION_SECRET` under 32 characters, a known placeholder, or containing `not-for-production`;
- `KEY_MODE=local` with an equally weak `LOCAL_MASTER_KEY`, or one equal to `SESSION_SECRET`;
- `DEPLOYONE_CLOUD=aws` with `AWS_ENDPOINT_URL` set;
- `COOKIE_SECURE` not true; `STORAGE=local`; `CORS_ORIGINS` containing `*`;
- `PUBLIC_URL` or `AGENT_GATEWAY_URL` not `https://`;
- `BUILDER_TLS=false`; `REGISTRY_INSECURE=true`; `ACME_DIRECTORY_URL` not `https://`;
- an empty `REDIS_URL`.

## Operator checklist

- Generate real `SESSION_SECRET` and `LOCAL_MASTER_KEY` values, or use `KEY_MODE=kms`
  (`aws-dev` and `aws-prod` do).
- Put the gateway on its own hostname with TLS (`agents_hostname` in Terraform); restrict
  `server_ssh_cidrs` to the servers you actually register.
- Keep the Terraform state in an encrypted, access-controlled backend: the `builder` module's
  TLS private keys are in it.
- Start with the Let's Encrypt staging directory until DNS for your domains points at your
  servers.
- Grant `admin` only to people who should release to production.
- Review `GET /api/v1/audit` for `*.confirmation_rejected` entries.
