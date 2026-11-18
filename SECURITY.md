# Security Policy

DeployOne holds SSH keys to your servers, your GitHub tokens and your applications'
secrets, and its central promise is that nothing reaches production without a second,
explicit human confirmation. We take reports seriously and respond quickly.

## Supported versions

| Version | Supported |
| --- | --- |
| 0.x (latest minor) | Yes |
| Older minors | No |

## Reporting a vulnerability

**Please do not open a public issue for security problems.**

Report privately through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository ("Security" tab, "Report a vulnerability").

Please include:

- the affected component (`apps/api`, `apps/agent`, `apps/web`, `infra/terraform/...`)
  and version or commit,
- a description of the issue and its impact,
- steps to reproduce, or a proof of concept,
- any suggested mitigation.

What to expect:

| Stage | Target |
| --- | --- |
| Acknowledgement | within 3 business days |
| Initial assessment and severity | within 7 business days |
| Fix or mitigation for critical and high issues | within 30 days |
| Coordinated public disclosure | after a fix is released, credited to you unless you prefer otherwise |

## Scope

In scope: the code in this repository and the infrastructure it provisions with its
default settings. We are especially interested in:

- any way to put a release into a production environment without the two-step
  confirmation (a direct deployment, a rollback, a webhook, a retry, a worker job, or
  anything else), or to confirm one with a token or digest other than the ones `create`
  returned, as a different person, or after the release it describes has changed,
- any way to make an agent run something outside its 11-operation allowlist, to make it
  accept a job not signed by its control plane, a job for another server, an expired job
  or a replayed one,
- any way to run a command on a registered server through DeployOne other than the
  documented setup steps and the agent's allowlist,
- any way for a Dockerfile under build to reach the control plane's network, containers,
  secrets or the Docker daemons of registered servers,
- any way to recover a sealed value (an environment secret, an SSH private key, a GitHub
  token, a webhook secret, the agent signing key) from the API, logs or database,
- a secret value appearing in plaintext in a build, release, runtime or setup log,
- any way for a member of one organization to see or change another organization's
  servers, projects, releases, domains or audit log,
- role bypasses (a viewer deploying, a deployer changing production, a deployer
  registering a server),
- a webhook accepted without a valid signature,
- authentication bypasses, or recovering a session, `SESSION_SECRET`, `LOCAL_MASTER_KEY`
  or a KMS-sealed value.

Out of scope:

- **The demo seed and the local stand-ins.** `make demo` creates published demo
  passwords; mock GitHub, the Pebble ACME test CA and the stand-in VPS containers are
  local test fixtures, never deployed.
- **What your own application does once it runs.** DeployOne runs the image you built;
  it does not sandbox your application beyond Docker's defaults.
- **Trust on first use of a server's SSH host key.** The first connection records the
  key it is shown; this is documented, and later connections pin it.
- **Redaction of transformed secrets.** Redaction is literal: an application that prints
  a secret base64 encoded or split across lines is not caught. Documented in
  [docs/architecture/threat-model.md](docs/architecture/threat-model.md).
- Findings that require a compromised host, a compromised AWS account, or leaked
  deployment secrets.
- Denial of service through resource exhaustion of a deployment you operate yourself.

## What this product actually protects

- **Production releases.** One path: `create` describes the release (commit, image
  digest, server, hostnames, variable names and a configuration version) and stores a
  hashed one-time token and a digest; `begin` requires the same person, still an admin,
  with that token and digest, before the expiry, re-describes the release from current
  state and refuses it if anything changed. The direct deployment and rollback routes
  answer `409 confirmation_required` for production, and the worker refuses a production
  release that has no executing confirmation. See
  [docs/architecture/confirmations.md](docs/architecture/confirmations.md).
- **Your servers.** The agent connects outbound only, has no listening port, and runs
  only jobs signed with the control plane's Ed25519 key pinned at enrollment, for its own
  server id, unexpired and not replayed, from an allowlist of 11 operations. See
  [docs/architecture/agent.md](docs/architecture/agent.md).
- **Builds.** Builds run on an isolated Docker daemon reached over mutual TLS, never the
  control plane's own Docker; no Docker socket is mounted anywhere in the control plane.
- **Secrets.** Sealed with envelope encryption bound to their record (AES-256-GCM locally,
  AWS KMS in `KEY_MODE=kms`), never returned by any API response, travelling sealed to the
  agent and opened only at delivery, and redacted from every log stream.
- **Isolation.** Every org-owned query is scoped structurally by `core/scope.py`; a
  resource of another organization answers 404.
- **Audit.** Every mutation is recorded; the `audit_logs` table is append-only, enforced
  by a database trigger.

Read [docs/architecture/security.md](docs/architecture/security.md) and
[docs/architecture/threat-model.md](docs/architecture/threat-model.md) before filing a
report, so it can focus on where the code differs from the design.

## Hardening checklist for operators

- Set real `SESSION_SECRET` and `LOCAL_MASTER_KEY` values (32+ random characters) or use
  `KEY_MODE=kms`; with `ENVIRONMENT=production` the boot guard refuses unsafe settings
  (plain HTTP public or agent gateway URLs, a build daemon without TLS, an insecure
  registry, local storage, insecure cookies, a wildcard CORS origin).
- Serve the agent gateway over HTTPS only (agents receive sealed secrets through it).
- Restrict `server_ssh_cidrs` in Terraform to the networks of your servers.
- Give the admin role only to the people who should be able to release to production;
  review members periodically.
- Verify each server's host key fingerprint on its page after registering it.
- Point `ACME_DIRECTORY_URL` at Let's Encrypt staging for a first run if your DNS is not
  settled yet, to avoid rate limits.
