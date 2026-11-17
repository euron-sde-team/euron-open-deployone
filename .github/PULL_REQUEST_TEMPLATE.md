## What and why

<!-- One paragraph: the problem, and how this change solves it. Link the issue. -->

## How it was verified

- [ ] `make lint typecheck test`
- [ ] `make agent-lint agent-test` (if the Go server agent changed)
- [ ] `make test-integration` (if the API, the worker, the agent gateway or database code changed)
- [ ] `make e2e` (if a user flow, the build pipeline or infrastructure changed)
- [ ] `make tf-validate tf-lint tf-security tf-aws-on-floci` (if Terraform changed)

## Checklist

- [ ] Docs updated (README, `docs/`, configuration reference) for any behavior or config change
- [ ] New Alembic revision instead of editing an applied one
- [ ] A production-environment release still goes through `confirmations/service.py` (token plus digest, same person); no new path reaches the release step without an `executing` confirmation
- [ ] The agent still accepts only the operations in its allowlist; a new operation is added to both the control plane and `apps/agent/internal/ops`, with tests for its refusals
- [ ] Environment secrets stay sealed at rest, are never returned by the API, and are redacted from build and runtime logs
- [ ] `make openapi` run if the API changed
- [ ] No secrets, account ids, real hostnames or em/en dashes (`make sanitize` is clean)
- [ ] Security-relevant change? Described the threat and mitigation above
