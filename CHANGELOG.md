# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - Unreleased

Initial release. See [docs/PLAN.md](docs/PLAN.md) for scope and acceptance criteria
A1 to A13.

### Added

- **Servers over SSH** (A1): register any VPS by host and key (generated, with its public
  half shown to authorize, or pasted). Setup connects over SSH, pins the host key,
  detects the OS, installs or starts Docker, health-checks it, installs the agent with a
  one-time enrollment token, and starts the reverse proxy, streaming every step live.
  `install.sh` is the one documented manual install command.
- **The agent** (A9): a standard-library Go binary that connects outbound only,
  long-polls the agent gateway and runs Ed25519-signed jobs from an 11-operation
  allowlist (pull, run, health, stop, remove, proxy and TLS operations), checked for
  server id, expiry and replay.
- **Real builds** (A2): GitHub repositories (personal access token), a clone of the exact
  commit into a throwaway workspace, `docker build` on an isolated build daemon over
  mutual TLS, push to a registry (a local registry, or ECR with repositories created on
  first push), images pulled by digest.
- **Releases**: start on a loopback port, health check, route through Traefik under a
  per-environment route lock, probe, stop the previous container; push-to-deploy for
  non-production environments through signed GitHub webhooks.
- **Two-step production confirmation** (A3): a release to production is described
  exactly, then confirmed by the same admin with a one-time token and a digest; a changed
  release answers `release_changed`. No override exists: direct deployments and rollbacks
  to production answer `confirmation_required`, the worker refuses a production release
  without an executing confirmation, and production auto-deploy is refused by a database
  constraint.
- **Domains and certificates** (A4): generated hostnames per environment and custom
  domains, certificates over ACME (Let's Encrypt; Pebble locally) issued and renewed by
  the proxy, verified by fetching the URL over HTTPS.
- **Live logs** (A5): build, release, runtime and setup logs over WebSockets from Redis
  Streams, with build and setup logs archived to object storage.
- **Safe failure and rollback** (A6, A7): a failed build or health check never touches
  the live release; one-click rollback re-points the proxy and stops the failed container.
- **Variables and secrets** (A8): sealed at rest (AES-256-GCM or KMS), secrets never
  returned, never build arguments, delivered sealed to the agent and redacted from every
  log as `[secret:NAME]`.
- **Organizations and roles** (A10, A11): structural tenant scoping in the repository
  layer; viewer, deployer and admin roles (admins alone register servers and touch
  production); instance administrators.
- **Dashboard**: Overview, Projects (environments, variables, domains), Deployments with
  live logs, Approvals, Servers with live setup logs, Settings (members, GitHub, audit
  log), Admin; dark and light, down to phone width.
- **Demo** (A13): `make demo` seeds Northwind Labs with a real server set up over SSH, two
  projects built from mock GitHub repositories and live releases served over HTTPS.
- **Infrastructure**: Terraform modules for network, database, cache, storage, KMS,
  secrets, ECR, the build host, the ECS service (api, gateway, worker, web, migrate) and
  observability; environments `local-floci`, `aws-dev`, `aws-prod`.

### Security

- Dependency baselines are free of known advisories: Next.js 15.5.29 and the agent built
  with Go 1.26.11 (`govulncheck` reports nothing), with `pip-audit` and `pnpm audit` clean.
- CI scans the full git history with gitleaks; the allowlist is limited to the demo's
  fictional keys.
