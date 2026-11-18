# Full CI pipeline (opt-in)

These workflows are the complete quality pipeline for Euron Open DeployOne. They are kept
here, outside `.github/workflows/`, so they do **not** run on the upstream repository. Only
the fast [`checks`](../workflows/checks.yml) workflow (lint, typecheck and unit tests for the
API, the web app and the Go agent, plus sanitization) runs there.

| Workflow | What it runs |
| --- | --- |
| [`ci.yml`](ci.yml) | Sanitization and OpenAPI drift; the agent's `go test` with the race detector; `make test-integration` (unit and integration suites against real Postgres, Redis, the isolated build daemon over mutual TLS, the registry, Pebble and the stand-in server `vps-test`, including real SSH registration, real `docker build`, real releases behind Traefik with real ACME certificates); then `make test-matrix` (storage local or S3, keys local or KMS, the S3 and KMS legs on Floci) |
| [`security.yml`](security.yml) | gitleaks over full history, CodeQL (Python, TypeScript and Go), pip-audit, pnpm audit, govulncheck for the agent |
| [`terraform.yml`](terraform.yml) | `terraform fmt` and `validate` for every environment, tflint, checkov, and the full `aws-dev` environment applied, re-planned and destroyed against Floci |
| [`docker.yml`](docker.yml) | Multi-arch (amd64, arm64) builds of `infra/docker/server.Dockerfile` (control plane with the agent binaries inside, repository-root context), `web.Dockerfile` and `vps.Dockerfile` (the stand-in server) |
| [`e2e.yml`](e2e.yml) | The full stack on the local AWS emulator: `make up`, `make demo` (real releases on the stand-in VPS), the Playwright browser tests and the Puppeteer QA sweep |

The integration and e2e workflows start privileged containers (the build daemon and the
stand-in servers run their own Docker Engine), which GitHub-hosted Ubuntu runners allow.

To enable them in your fork, move them into `.github/workflows/`:

```bash
git mv .github/workflows-full/*.yml .github/workflows/
```

Every gate is also runnable locally:
`make lint typecheck test test-integration test-matrix e2e qa tf-validate tf-lint tf-security tf-aws-on-floci sanitize`.
