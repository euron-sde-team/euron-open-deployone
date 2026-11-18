# Contributing

Thanks for helping improve Euron Open DeployOne. This guide covers the workflow, the bar a
change has to clear, and the conventions the codebase follows.

## Ground rules

- **Open an issue first** for anything larger than a bug fix or a docs tweak, so we can
  agree on the approach before you invest time.
- **One concern per pull request.** A refactor and a feature are two PRs.
- **Security issues go through private reporting**, never a public issue. See
  [SECURITY.md](SECURITY.md).
- By contributing you agree your work is released under the [MIT License](LICENSE).

## Development setup

Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and
pnpm 9 (`corepack enable`). Go 1.24 is optional: the Makefile runs the agent's toolchain
in a pinned container when `go` is not installed.

```bash
make up          # Postgres, Redis, Floci (provisioned by Terraform), the build daemon,
                 # the registry, mock GitHub, the ACME test CA, a stand-in VPS, api, gateway,
                 # worker and web
make demo        # Northwind Labs: real SSH setup, real builds, live releases over HTTPS
make test        # unit tests (API, web and the Go agent)
```

[docs/guides/quickstart-local.md](docs/guides/quickstart-local.md) walks through the local
stack and your first release in detail.

## Before you open a pull request

Each of these must pass:

```bash
make lint typecheck test
make test-integration                  # the API, gateway and worker against Postgres, Redis,
                                       # the build daemon, the registry, the ACME test CA and
                                       # a real test server
make test-matrix                       # when you touched storage, sealing or log archiving
make e2e                               # when you touched a dashboard flow
make tf-validate tf-lint tf-security   # when you touched infra/terraform
make tf-aws-on-floci                   # same: apply, re-plan and destroy aws-dev against Floci
make openapi                           # when you changed an endpoint (checked for drift)
make sanitize                          # no credentials, account ids, resource ids or dashes
```

## Conventions

**Package by domain.** `apps/api/src/deployone/<domain>/` owns its `router.py` (HTTP only,
no SQL, no business rules), `schemas.py` (the public contract), `service.py` (the business
rules), `repository.py` where it has queries of its own, and `models.py`. Dependencies
point inward. A domain calls another domain's **service**, never its models directly.

**Tenant scoping is structural.** Every org-owned query goes through
`core/scope.py`'s `ScopedRepository`, which adds the `org_id` filter itself and refuses to
add a row for another organization. A lookup outside the caller's organization answers
404, never 403. `tests/unit/system/test_cli_and_openapi.py` checks every tenant table carries a
mandatory `org_id`, and `tests/integration/isolation/` proves it across organizations.

**Production has exactly one way in.** A new action that changes what runs in a
production environment goes through `confirmations/service.py`'s
`create`/`begin`/`finish` flow and its payload digest (see
[ADR-0002](docs/architecture/adr/0002-two-step-confirmation-bound-to-digest.md)), and the worker's
check that refuses a production release without an executing confirmation stays the last
line. Never add a flag, a role or an endpoint that skips it. The integration suite proves
there is no override path; keep it that way.

**The agent only does what it is allowed to.** The agent's operation allowlist lives in
two places (`apps/agent/internal/ops` and `agents/models.py`), kept identical by
`tests/unit/agents/test_ops.py`. A new operation is added to both, with parameter
validation on both sides, and is signed like every other job. There is no general command
execution operation and there will not be one.

**Secrets never reach a log.** Anything that streams output (build, release, runtime,
setup) passes it through `logs/redaction.py` with the secrets that stream could contain.

**The caching layers are documented, not incidental.** A change to a cache's TTL, key
shape or invalidation updates the caching table in
[docs/architecture/HLD.md](docs/architecture/HLD.md) in the same PR.

**Configuration is validated.** A new setting goes in `core/config.py`, is documented in
[docs/guides/configuration.md](docs/guides/configuration.md) in the same PR, and
security-relevant ones are enforced by `Settings.problems()` at boot in production.

**Database changes are new migrations.** Add an Alembic revision under
`apps/api/src/deployone/migrations/versions/`. Never edit an applied one.
`tests/integration/system/test_migrations.py` fails when a model and the migrations
disagree.

**Background work is a real CLI subcommand.** `deployone worker` and `deployone gateway`
are wired to real Compose services and real ECS task definitions. A new process follows
the same pattern.

**Comments explain why.** The code says what it does. Comments are for the constraint, the
incident, or the trade-off that made it this way.

**Style.** ruff and mypy `--strict` for Python; ESLint and TypeScript strict for the web;
gofmt, go vet and golangci-lint for the agent. No em dashes or en dashes anywhere, in
code, comments, docs, commit messages or PR text (the sanitization check enforces it; use
a colon, a comma, parentheses, a period, or "to" for a range instead).

## Commit messages

Imperative mood with an optional scope: `release: stop the previous container before
recording the release live`, `agent: refuse a route for a host another route owns`.
Explain the why in the body when it is not obvious. No em dashes or en dashes.

## Architecture decisions

Significant decisions are recorded in
[docs/architecture/adr/](docs/architecture/adr/). If your change reverses or extends one,
add a new ADR rather than editing the old one.
