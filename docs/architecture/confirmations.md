# Confirmations: the production release gate

DeployOne's flagship guarantee (acceptance criterion A3): a release to a production
environment cannot happen without a second, explicit, auditable confirmation, by the person
who prepared it, of exactly what will run and where. There is no override path anywhere in
0.1.0. This page describes the gate end to end; the decision record is
[ADR-0002](adr/0002-two-step-confirmation-bound-to-digest.md).

Code: `apps/api/src/deployone/confirmations/` (`payload.py`, `service.py`, `router.py`),
`deployments/service.py` (`refuse_production`), `deployments/release.py`
(`_production_gate`, `_finish`), `github/webhooks.py`, and the dashboard's
`apps/web/src/features/approvals/`.

## Every path to production

| Path | What happens for a production environment |
| --- | --- |
| `POST /api/v1/deployments` | 409 `confirmation_required`, before the role check, for every role |
| `POST /api/v1/deployments/{id}/rollback` | 409 `confirmation_required` |
| A push webhook | Skipped (listed in `production_not_deployed`); production cannot have `auto_deploy` (database CHECK `ck_environments_no_auto_deploy_to_production`, and the API refuses `auto_deploy=true` for production with 422 `production_auto_deploy_refused`) |
| An extra field (`force`, `skip_confirmation`, ...) | 422 `validation_error`: request models forbid unknown fields |
| A deployment row inserted some other way | The worker marks it `refused` unless its confirmation is `executing` and names exactly that deployment, environment and build |
| `POST /api/v1/confirmations` then `.../begin` | The only way in |

## Step one: prepare (`create`)

`POST /api/v1/confirmations` with `{kind, environment_id, build_id}` for a deploy, or
`{kind: "rollback", environment_id, deployment_id}` for a rollback (the release to restore,
which must have been live before in the same environment). Admins only (403
`insufficient_role` otherwise); 422 `not_production` for a non-production environment.

`payload.describe` turns the release into data. The build must have succeeded and have an
image digest; it must belong to this environment's project.

```json
{
  "kind": "deploy",
  "project":     {"id": "...", "name": "Storefront"},
  "environment": {"id": "...", "name": "production", "kind": "production"},
  "server":      {"id": "...", "name": "edge-1", "host": "vps-1"},
  "image":       {"repository": "registry:5000/northwind-labs/storefront", "tag": "b2", "digest": "sha256:..."},
  "build":       {"id": "...", "number": 2},
  "commit":      {"sha": "...", "branch": "main", "message": "..."},
  "release":     {"container_port": 8080, "health_path": "/healthz"},
  "domains":     ["production-storefront.apps.northwind.test", "shop.northwind.test"],
  "configuration": {"variables": ["APP_GREETING", "LOG_LEVEL"], "secrets": ["PAYMENT_API_KEY"], "version": "<sha256>"},
  "replaces":    {"deployment_id": "...", "number": 3, "build_number": 1, "image_digest": "sha256:..."},
  "restores":    null
}
```

`configuration.version` is SHA-256 over each variable's id, key, secret flag, build-time flag
and update time: it changes whenever any variable is added, removed or re-set, without
hashing or revealing a single value. The **digest** is SHA-256 over the canonical JSON of
the payload (`orjson`, sorted keys).

Stored: a `confirmations` row with status `pending`, the payload, the digest, a summary
line, `requested_by`, `expires_at = now + CONFIRMATION_TTL_S` (default 900s) and the SHA-256
of a fresh one-time token (`secrets.token_urlsafe(24)`). The token is in the response
(`confirm_token`) and never again. Audit: `deploy.requested` (or `rollback.requested`) with
the image, server and digest. Nothing reaches a server and no deployment row exists.

## Step two: confirm (`begin`)

`POST /api/v1/confirmations/{id}/begin` with `{confirm_token, digest}`. In order, under a
row lock on the confirmation:

| Check | Failure |
| --- | --- |
| Status is `pending` | 409 `confirmation_used` |
| Not past `expires_at` | 410 `confirmation_expired` (the row becomes `expired`) |
| The caller is `requested_by` | 403 `not_your_confirmation` |
| SHA-256 of the token equals `token_hash` (constant time) | 403 `token_mismatch` |
| The digest equals the stored digest (constant time) | 409 `digest_mismatch` |
| The caller is still an admin of the organization | 403 `insufficient_role` |
| The release described again from current state has the same digest (environment row locked) | 409 `release_changed` |

Each failure after the first writes `<kind>.confirmation_rejected` with its reason
(`expired`, `different_person`, `wrong_token`, `digest_mismatch`, `not_admin`,
`release_changed`) and increments `deployone_confirmations_total{stage="rejected"}`.

On success, one transaction: status `executing`, `decided_at`, the `<kind>.confirmed` audit
entry (with digest, image, server and environment), and the production deployment (trigger
`confirmation`, bound by `confirmation_id`), whose id is stored on the confirmation. The
worker is woken. Because the row is locked and must be `pending`, a double submit creates
exactly one deployment.

## Release and finish

The worker claims the deployment like any other and runs `_production_gate` first (see
[LLD.md](LLD.md)). The release then follows the normal path: pull by digest, start, health
check, route, probe, stop the previous release. `_finish` records the deployment as `live` or
`failed` and calls `confirmations.finish`, which moves the confirmation from `executing` to
`executed` or `failed` with the deployment id and error, and writes `<kind>.executed` or
`<kind>.failed`. A failed production release leaves the previous release serving (A6).

## Cancel and expiry

`POST /api/v1/confirmations/{id}/cancel` by its author or any admin: `cancelled`,
`<kind>.cancelled`. The worker's housekeeping (every 30 seconds) moves `pending`
confirmations past their expiry to `expired` with `<kind>.expired`, using
`ix_confirmations_pending`.

## What invalidates a prepared release

Anything in the payload: another build, the environment moved to another server, its port
or health path changed, a domain attached or detached, any variable or secret added,
removed or re-set, another release going live in the environment, or the build becoming
unreleasable. The person prepares again and reviews what would run now.

## The dashboard

**Approvals** shows pending confirmations and the most recent decisions. The release dialog on a production
environment is two explicit steps ("Step 1 of 2", "Step 2 of 2"): prepare, then review the
image digest, server, hostnames and the variable and secret names, tick "I reviewed the
image digest", and confirm. The one-time token is kept in `sessionStorage` for that tab only
(`features/approvals/token-store.ts`) and forgotten once used, so step two is possible only
where step one was taken. A pending release prepared by someone else shows who prepared it
and cannot be confirmed by the viewer (`yours: false`).

## Who can do what

| Role | Prepare | Confirm | Cancel |
| --- | --- | --- | --- |
| viewer, deployer | No | No | No |
| admin | Yes | Only their own, while still admin | Their own, or any as admin |
| instance administrator | Yes (admin everywhere) | Only their own | Yes |

## Tests

`apps/api/tests/integration/confirmations/test_production_gate.py` covers every row of the
tables above (direct deploy refused, no override field, prepare runs nothing, one bound
deployment, wrong token and wrong digest, another admin, the instance administrator, deployers
and viewers, a demoted author, expiry, a change after preparing, double submit, production
rollback, the database CHECK, the worker refusing an unconfirmed production deployment,
cancel). `tests/integration/deploy/test_real_deploy_flow.py` releases to production through
the gate on a real server, and `e2e/tests/04-production-confirmation.spec.ts` does it through
the dashboard.
