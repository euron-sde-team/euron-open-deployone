# Testing

Every gate below runs locally against Docker; none of it touches a real AWS account. Test
counts and coverage from the most recent full run: see the README testing table.

## Static

```sh
make lint         # ruff check + ruff format --check (api), eslint (web), golangci-lint (agent)
make typecheck    # mypy --strict (api), tsc --noEmit (web)
make agent-lint   # the agent only: golangci-lint v2 (gofmt, govet, gosec, errorlint, misspell, unconvert)
```

The agent's linters run in the pinned `golangci/golangci-lint:v2.5.0-alpine` container, so no
local Go is needed. Most recent run: see the README testing table.

## Unit tests

```sh
make test         # go test (agent), pytest tests/unit (api), vitest (web)
make agent-test   # the agent only (local go, or the pinned golang:1.24.9-alpine3.22 container)
```

No network, no database, no Docker daemon. What they cover:

| Suite | Covers |
| --- | --- |
| `apps/api/tests/unit/agents` | The Python and Go allowlists are identical; every operation's parameter model refuses what it should (bad names, registries, ports, labels, unknown fields) |
| `apps/api/tests/unit/confirmations` | The release payload and its digest: canonical, stable, changes with every field that matters |
| `apps/api/tests/unit/logs` | Redaction: literal secrets longest first, DeployOne and GitHub credential shapes, URL credentials |
| `apps/api/tests/unit/builds` | The clone guards (branch and commit patterns, http(s) only, refused before git runs), the build daemon's client TLS (PEMs from the environment written owner-only, or a mounted directory), ECR repository creation |
| `apps/api/tests/unit/servers` | The shell scripts DeployOne runs on servers |
| `apps/api/tests/unit/core` | The production guard (every unsafe option listed, safe settings boot), sealing bound to its context, passwords, sessions and tokens, the in-memory cache's expiry, eviction and limits, host checks |
| `apps/api/tests/unit/deployments` | Container naming |
| `apps/api/tests/unit/system` | Every CLI command parses; the OpenAPI document matches the app; every tenant table has a `NOT NULL org_id` |
| `apps/api/tests/unit/mockgithub` | The local GitHub stand-in |
| `apps/agent/internal/{envelope,ops,proxy,docker}` | Signature, server, expiry and replay checks; operation validation; Traefik route rendering and host conflicts; the Docker client |
| `apps/web/test` | Formatting, short SHAs, status chips, navigation, roles, the auth redirect, and the confirmation token store (this tab only, never `localStorage`) |

Counts: see the README testing table.

## Integration tests

```sh
make test-integration
```

`scripts/test-db.sh` first makes sure everything the suite talks to is running, reusing the
Compose services when the stack is up and otherwise starting only those: Postgres, Redis,
the registry, the build daemon, Pebble, Pebble with 20-minute certificates, challtestsrv and
the test server `vps-test` (profile `test`). It copies the build daemon's client certificate
to `apps/api/.data/builder-certs` and builds the agent binaries into `apps/api/.data/agent-bin`.
Then `pytest tests` runs the unit and integration suites together with coverage, against its
own database (`deployone_test`; the name must contain `test` and the host must be local, or
the suite refuses) and its own Redis index (15). The API, the gateway and the worker run
in-process; the agent runs for real on `vps-test` and reaches the in-process gateway through
`host.docker.internal`.

| Suite | Covers |
| --- | --- |
| `integration/auth` | Sign-in, sign-out revoking the session, wrong password and lockout, the CSRF header on cookie changes, password change ending other sessions, the login rate limit |
| `integration/orgs` | Roles: what viewers, deployers and admins may and may not do (A11) |
| `integration/isolation` | Every route answers 404 for another organization's ids; scoped writes (A10) |
| `integration/servers` | Server registration API, host checks, sealed keys never returned, install command |
| `integration/projects` | Projects, environments and generated hostnames, sealed variables with secrets never returned (A8), deployment and rollback rules, attaching and detaching domains |
| `integration/github` | Connecting GitHub and a repository, webhook signature, deduplication, production never deployed by a push |
| `integration/gateway` | Enrollment, agent authentication, an agent sees only its own server's operations and deployments |
| `integration/confirmations` | The production gate, one test per rule: no direct path, no override field, author only, token, digest, demoted author, instance administrator, expiry, a change after preparing, double submit, rollback, the database CHECK, the worker's own refusal (A3) |
| `integration/system` | The migrations build exactly the models; health, readiness, metrics and meta; `/api/v1/system` for instance administrators only; one error shape and body limits; the audit log refusing `UPDATE` and `DELETE` |
| `integration/deploy` (marker `deploy`) | The real thing, in order, on `vps-test`: registration over SSH (A1), a real build and container (A2), live build and runtime logs with secrets redacted (A5, A8), a webhook deploy, a failing health check and a failing build keep the previous release (A6), rollback (A7), a production release through the confirmation (A3), a custom domain with a real ACME certificate that renews within the test (A4), the one-line install command (A12). Every assertion about a release fetches the deployed URL over HTTPS verified against the ACME test CA's root, or asks the server's Docker |

The `deploy` tests skip with a clear message when their services are not running; `make
test-integration` always starts them. Counts and coverage: see the README testing table.

## Test matrix

```sh
make test-matrix
```

Runs the integration suite (`-m integration`, the real deploy flow included) under every
backend combination DeployOne's code branches on in 0.1.0: `storage=local|s3` x
`key_mode=local|kms` (`core/storage.py`'s `ObjectStorage`, `core/sealing.py`'s `KeySealer`),
each against its own database, the `s3` and `kms` legs against Floci (started, with the
`local-floci` Terraform applied, when it is not already up). Result: see the README testing
table.

## OpenAPI drift

```sh
make openapi
```

Regenerates `docs/api/openapi.yaml` from the FastAPI app (`deployone openapi`).
`tests/unit/system/test_cli_and_openapi.py::test_openapi_document_matches_the_app` fails when
the committed document differs from the live app. The web app's types are generated from
this file (`pnpm gen:api`), never written by hand.

## End to end (Playwright)

```sh
make up && make demo
make e2e
```

Chromium against the seeded stack, one worker, in file order:

| Spec | Journey |
| --- | --- |
| `01-auth.spec.ts` | Sign in, a wrong password said plainly, sign out |
| `02-register-server.spec.ts` | Register a server over SSH with a generated key |
| `03-deploy-and-logs.spec.ts` | Deploy staging: a real image, its logs streamed live with secrets redacted, served over HTTPS |
| `04-production-confirmation.spec.ts` | The flagship: the direct route refuses (409), a `force` field is rejected (422), the two-step dialog, the digest, the reviewed checkbox, a live production release served over HTTPS; a prepared release waits in Approvals and only its author can confirm it |
| `05-rollback.spec.ts` | One-click rollback, verified by fetching the previous version |
| `06-domains.spec.ts` | Attach a domain and get a real ACME certificate |
| `07-webhook.spec.ts` | A signed push deploys staging and never production |
| `08-roles-and-audit.spec.ts` | Viewers see no deploy controls, deployers cannot touch production, and the audit log records releases, confirmations and server setup |

Count and run history: see the README testing table.

## Browser QA (Puppeteer)

```sh
make qa
```

Signs in through the real login form as the admin, the deployer, the viewer and the instance
administrator `make demo` creates, visits every page in light and dark mode at desktop and
phone width, saves screenshots to `scripts/qa/output`, and fails on console errors, failed or
4xx/5xx requests, broken images, error states, empty pages with no explanation, or horizontal
overflow. `make screenshots` renders the curated set in `docs/assets/screenshots` and the tour
GIF. Page views and result: see the README testing table.

## Infrastructure

```sh
make tf-validate      # terraform validate, every env (no backend, no credentials)
make tf-lint          # tflint, every module and env
make tf-security      # checkov; every skip carries its reason inline
make tf-aws-on-floci  # aws-dev planned, applied, re-planned (no adds or replacements), destroyed on a throwaway Floci
```

Terraform runs from the pinned `hashicorp/terraform:1.16.6` container when there is no local
binary. `local-floci` is also applied by every `make up`, and the running app then really uses
its bucket and KMS key. `tf-aws-on-floci` copies the tree to a temp directory, starts its own
Floci on port 6296, and adds override files there (never in the repository) for the few
attributes Floci does not persist. Results: see the README testing table.

## Sanitization

```sh
make sanitize
```

Scans every committable file for cloud credentials, private key blocks, possible account and
resource ids, endpoint hostnames, token shapes, committed env files, and em or en dashes
(banned everywhere in this program's repositories).

## Purpose check

| AC | Verified by |
| --- | --- |
| A1 register over SSH | `integration/deploy::test_a1_register_a_server_over_ssh`, `e2e/tests/02-register-server.spec.ts` |
| A2 real build and run | `integration/deploy::test_a2_build_a_real_image_and_run_it`, `e2e/tests/03-deploy-and-logs.spec.ts` |
| A3 production confirmation | `integration/confirmations/test_production_gate.py`, `integration/deploy::test_a3_production_release_through_the_confirmation`, `e2e/tests/04-production-confirmation.spec.ts` |
| A4 ACME certificate, renewed | `integration/deploy::test_a4_custom_domain_gets_a_real_certificate_and_it_renews`, `e2e/tests/06-domains.spec.ts` |
| A5 live logs | `integration/deploy::test_a5_a8_build_and_runtime_logs_stream_and_secrets_are_redacted`, `e2e/tests/03-deploy-and-logs.spec.ts` |
| A6 failure keeps the live release | `integration/deploy::test_a6_a_failing_health_check_keeps_the_previous_release`, `test_a6_a_failing_build_never_touches_the_server` |
| A7 rollback | `integration/deploy::test_a7_one_click_rollback_restores_the_previous_version`, `e2e/tests/05-rollback.spec.ts` |
| A8 secrets sealed and redacted | `unit/logs`, `integration/projects`, `integration/deploy::test_a5_a8_...` |
| A9 scoped agent operations | `unit/agents`, `apps/agent/internal/envelope` and `ops` tests, `integration/gateway` |
| A10 tenant isolation | `integration/isolation`, `unit/system` (`org_id` on every tenant table) |
| A11 roles | `integration/orgs`, `integration/confirmations`, `e2e/tests/08-roles-and-audit.spec.ts` |
| A12 no paid dependency, one-line install | `integration/deploy::test_a12_one_line_install_command`; the whole stack runs from `make up` |
| A13 a real demo | `make demo` (every release in it is a real build and container), `e2e` runs against it |
