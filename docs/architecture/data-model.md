# Data model

PostgreSQL 16, one Alembic revision (`apps/api/src/deployone/migrations/versions/0001_initial_schema.py`).
Every tenant table carries a mandatory `org_id` foreign key to `organizations` (`ON DELETE
CASCADE`) and is only ever read through a scoped repository (`core/scope.py`); a unit test
asserts the column exists and is `NOT NULL` on every tenant table. Statuses and kinds are
CHECK constraints, so an invalid value is refused by the database, not only by the API.

## Tables

| Table | Holds | Key constraints |
| --- | --- | --- |
| `users` | Email, name, argon2 password hash, `role` (`user`, or `admin` for an instance administrator), `disabled`, `failed_logins`, `locked_until`, `session_version` | `uq_users_email_lower` (unique on `lower(email)`), `ck_users_role` |
| `organizations` | Tenants: name, `slug` | `slug` unique |
| `memberships` | A user's role in an organization: `viewer`, `deployer`, `admin` | Primary key `(org_id, user_id)`, `ck_memberships_role` |
| `revoked_sessions` | Signed-out session ids (`jti`) until they would have expired | Kept in Postgres, not the cache, so an eviction cannot bring a signed-out session back |
| `servers` | Name, host, port, username, `key_source` (`generated` or `provided`), `ssh_private_key_sealed`, `ssh_public_key`, the pinned `host_key` and its fingerprint, `status`, OS, architecture, Docker version, `labels`, `base_domain`, last heartbeat and `last_health`, setup claim and timing, `setup_log_key` | `uq_servers_org_name`, `ck_servers_status` (`pending`, `connecting`, `installing`, `ready`, `offline`, `failed`) |
| `server_agents` | One agent credential per server: the enrollment token hash and expiry, the agent secret hash, enrollment time, version, hostname, last seen | `server_id` unique, `enrollment_token_hash` unique, `ix_server_agents_secret` unique on `secret_hash`. Only hashes are stored |
| `github_connections` | One GitHub token per organization (sealed), the GitHub login, the last four characters for display | `org_id` unique |
| `repositories` | The repository a project builds from: `full_name`, clone and HTML URLs, default branch, `dockerfile_path`, `build_context`, the webhook id and its sealed signing secret, `webhook_error` | `project_id` unique (one repository per project); `ix_repositories_full_name` for webhook lookups |
| `projects` | Name, `slug`, description, `next_build_number`, `next_deployment_number` | `uq_projects_org_slug`. The two counters are incremented with one `UPDATE ... RETURNING`, so numbers never collide |
| `environments` | A project on one server: `name`, `kind` (`development`, `staging`, `production`), `branch`, `server_id`, `container_port`, `health_path`, `auto_deploy`, the generated `hostname`, `current_deployment_id`, `position` | `uq_environments_project_name`, `ck_environments_kind`, `ck_environments_container_port`, **`ck_environments_no_auto_deploy_to_production`** (`kind <> 'production' OR auto_deploy = false`), `server_id` is `ON DELETE RESTRICT`, `fk_environments_current_deployment` (`SET NULL`) |
| `environment_variables` | `key`, `value_sealed` (every value is sealed, plain variables included), `is_secret`, `build_time` | `uq_environment_variables_key` (`environment_id`, `key`), `ck_environment_variables_secret_not_build` (`NOT (is_secret AND build_time)`: a secret can never become a build argument baked into image history) |
| `builds` | One commit of a project: `number`, `branch`, `commit_sha`, message, author, `status`, `image_ref`, `image_digest`, `error`, `log_key`, `log_lines`, `trigger`, the environment whose build-time variables were used, claim and timing | `ck_builds_status` (`queued`, `cloning`, `building`, `pushing`, `succeeded`, `failed`), `ck_builds_trigger` (`manual`, `webhook`), partial index `ix_builds_queued` |
| `deployments` | One release of one build to one environment: `number`, `kind` (`deploy`, `rollback`), `status`, `trigger` (`manual`, `webhook`, `confirmation`), `confirmation_id`, `previous_deployment_id`, `rollback_of_id`, the container name, id and loopback `host_port`, `failure_stage`, `error`, who triggered it, claim and timing (`started_at`, `live_at`, `finished_at`) | `ck_deployments_status` (`queued`, `building`, `releasing`, `live`, `failed`, `superseded`, `rolled_back`, `refused`), `ck_deployments_kind`, `ck_deployments_trigger`, **`uq_deployments_one_active_per_environment`** (unique `environment_id` where status is `building` or `releasing`), partial index `ix_deployments_queued`, `fk_deployments_confirmation` (`SET NULL`) |
| `confirmations` | A prepared production release: `kind` (`deploy`, `rollback`), `status`, the environment, build and (for a rollback) the release being restored, `requested_by`, **`token_hash`** (the token itself is never stored), **`digest`** (SHA-256 of the canonical payload), `summary`, `payload` (JSONB, exactly what will run), the `deployment_id` it created, `result`, `error`, `expires_at`, `decided_at`, `executed_at` | `ck_confirmations_kind`, `ck_confirmations_status` (`pending`, `executing`, `executed`, `failed`, `cancelled`, `expired`), partial index `ix_confirmations_pending` on `expires_at` for the expiry sweep and pending counts |
| `agent_jobs` | One operation queued for one server's agent: `op`, `params` (non-secret, what the audit trail and API may show), `sealed_secrets` (dropped on completion or expiry), `status`, `result`, `error`, `expires_at`, delivery and finish times, the deployment it belongs to | `ck_agent_jobs_op` (exactly the 11 allowed operations), `ck_agent_jobs_status` (`queued`, `delivered`, `succeeded`, `failed`, `expired`), partial index `ix_agent_jobs_server_queued` for the long-poll |
| `domains` | A custom hostname on an environment: `status` (`pending`, `issuing`, `active`, `failed`), `status_detail`, `issuing_since`, and the certificate last seen (issuer, subject, serial, validity, checked at, renewal count) | `uq_domains_hostname_lower`: unique on `lower(hostname)` across the whole installation (DNS points a name at one server), `ck_domains_status` |
| `audit_logs` | Append-only: actor (id, email, role, IP), `action`, target, `details` (JSONB), `org_id`, `project_id`, `at` | Trigger `audit_logs_no_change` (`BEFORE UPDATE OR DELETE`, raises) via `audit_logs_append_only()`. Indexes for keyset pagination and every filter the API exposes: `(org_id, id)`, `(project_id, id)`, `(org_id, actor_id, id)`, `(org_id, action varchar_pattern_ops)` for prefix filters |
| `worker_heartbeats` | One row per worker process: name, started, last seen, version, loop stats | Upserted every loop; surfaced on `GET /api/v1/system` |
| `system_keys` | Installation keys: the agent signing key's sealed private half and its public half | Primary key `name`; created once with `INSERT ... ON CONFLICT DO NOTHING` |

## Indexes behind the API

Every list the API exposes is one indexed query, newest first, keyset-paginated where the
table grows without bound:

- `deployments`: `ix_deployments_org_created (org_id, created_at, id)` for history,
  `ix_deployments_environment_created`, `ix_deployments_project_created`.
- `confirmations`: `ix_confirmations_org_created (org_id, created_at, id)`,
  `ix_confirmations_environment_created`.
- `builds`: `ix_builds_org_created`, `ix_builds_project_created`.
- `agent_jobs`: `ix_agent_jobs_deployment (deployment_id, created_at)` for a deployment's steps.
- `servers`: `ix_servers_org_created`; `environments`: `ix_environments_server`;
  `domains`: `ix_domains_environment`.

## Reference cycle

`environments.current_deployment_id -> deployments` and `deployments.confirmation_id ->
confirmations -> environments` form a cycle; the migration adds those two foreign keys
after all three tables exist (`fk_environments_current_deployment`,
`fk_deployments_confirmation`), both `ON DELETE SET NULL`.

## What is not in Postgres

- **Log lines.** Live in Redis Streams (`d1:logs:<kind>:<id>`); build and setup logs are
  archived gzipped to object storage (`logs/<kind>/<id>.log.gz`) and the row keeps only
  `log_key` / `setup_log_key`.
- **Plaintext secrets.** Every secret column is a sealed blob (`*_sealed`, `sealed_secrets`)
  or a SHA-256 hash (`token_hash`, `secret_hash`, `enrollment_token_hash`).
- **Images.** In the registry; rows keep `image_ref` and `image_digest`.
- **Route files and certificates.** On each server, under the agent's data directory.
