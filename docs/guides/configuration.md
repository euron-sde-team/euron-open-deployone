# Configuration

Every runtime setting comes from the environment and is validated once at boot by
`Settings` (`apps/api/src/deployone/core/config.py`), shared by the API, the agent gateway,
the worker and the CLI. Names are case-insensitive; list settings are comma-separated (not
JSON). `make env` generates `deploy/compose/.env` for local use with random secrets; it is
gitignored, and it is the one file an operator edits for a local deployment.
`deploy/compose/compose.yaml` sets the rest for the local stack.

## Core

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `environment` | `ENVIRONMENT` | `development` | `development`, `test` or `production`. `production` turns on the boot guard below |
| `log_level` | `LOG_LEVEL` | `INFO` | Structured JSON logs either way |
| `cloud` | `DEPLOYONE_CLOUD` | `local` | `local`, `floci` or `aws`. Informational, except that the guard refuses `aws` with `AWS_ENDPOINT_URL` set. App code has no emulator branch |
| `database_url` | `DATABASE_URL` | `postgresql+asyncpg://deployone:deployone@localhost:6242/deployone` | DeployOne's own database |
| `db_pool_size` / `db_max_overflow` / `db_pool_timeout_s` | `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT_S` | `10` / `20` / `10.0` | Per process. Keep `replicas x (pool + overflow)` under the database's `max_connections` |
| `redis_url` | `REDIS_URL` | `redis://localhost:6279/0` | **Required**: wake-ups, the agents' long-poll, live log streams, webhook deduplication, caches and rate limits. Durable state is always in Postgres |
| `max_body_bytes` | `MAX_BODY_BYTES` | 1,000,000 | Request body cap (the GitHub webhook route allows 25 MB) |
| `otel_enabled` | `OTEL_ENABLED` | `false` | Installs an OTLP trace exporter, configured by the standard `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_SERVICE_NAME` |

## Sessions and the public origin

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `session_secret` | `SESSION_SECRET` | dev placeholder | Signs session JWTs. 32+ random characters in production (guard) |
| `session_ttl_hours` | `SESSION_TTL_HOURS` | `12` | |
| `cookie_secure` | `COOKIE_SECURE` | `false` | Must be `true` in production (guard) |
| `cors_origins` | `CORS_ORIGINS` | `http://localhost:6210,http://127.0.0.1:6210` | Also the WebSocket `Origin` allowlist. Never `*` in production (guard) |
| `public_url` | `PUBLIC_URL` | `http://localhost:6210` | Where people open the dashboard. `https://` in production (guard) |
| `webhook_base_url` | `WEBHOOK_BASE_URL` | empty | Base for the webhook URL registered on GitHub (`<base>/api/v1/webhooks/github`); empty means `PUBLIC_URL`. Locally `http://api:8080`, because the mock GitHub delivers on the Compose network |
| `forwarded_allow_ips` | `FORWARDED_ALLOW_IPS` | `127.0.0.1` | `X-Forwarded-For` is trusted only from here (the load balancer's network on AWS); rate limits key on the resulting client address |
| `port` | `PORT` | `8080` | `deployone serve`'s default port (the gateway defaults to 8081) |

## Sealing and storage

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `key_mode` | `KEY_MODE` | `local` | `local`: AES-256-GCM with a key derived from `LOCAL_MASTER_KEY`. `kms`: AWS KMS Encrypt and Decrypt with the record bound into the encryption context. Both are implemented and exercised by `make test-matrix` |
| `local_master_key` | `LOCAL_MASTER_KEY` | dev placeholder | With `key_mode=local`, anyone holding it and the database can open every sealed secret. 32+ random characters and different from `SESSION_SECRET` in production (guard) |
| `kms_key_id` | `KMS_KEY_ID` | `alias/deployone-local` | Used with `key_mode=kms` |
| `storage` | `STORAGE` | `local` | `local` or `s3`, for archived build and setup logs. `s3` in production (guard): every API replica must read logs the worker wrote |
| `objects_bucket` | `OBJECTS_BUCKET` | `deployone-local-objects` | |
| `local_storage_dir` | `LOCAL_STORAGE_DIR` | `./.data/objects` | |
| `work_dir` | `WORK_DIR` | `./.data/work` | Throwaway clone workspaces, one directory per build, deleted after |
| `aws_region` / `aws_endpoint_url` / `s3_force_path_style` | `AWS_REGION` / `AWS_ENDPOINT_URL` / `S3_FORCE_PATH_STYLE` | `us-east-1` / unset / `false` | Set `AWS_ENDPOINT_URL` to Floci locally; unset on AWS (guard) |

## GitHub

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `github_api_url` | `GITHUB_API_URL` | `https://api.github.com` | Or `https://<host>/api/v3` for GitHub Enterprise Server. Locally the mock GitHub (`http://mock-github:6251`) |
| `github_timeout_s` | `GITHUB_TIMEOUT_S` | `15.0` | Outbound HTTP timeout |
| `github_cache_ttl_s` | `GITHUB_CACHE_TTL_S` | `60` | The repository picker cache, see [HLD.md](../architecture/HLD.md) |
| `webhook_rpm` | `WEBHOOK_RPM` | `600` | Webhook deliveries per source IP per minute |

## Builds and the registry

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `builder_docker_host` | `BUILDER_DOCKER_HOST` | `tcp://localhost:6237` | The isolated build daemon. Locally `tcp://builder:2376`; on AWS the build host from the `builder` module |
| `builder_tls` | `BUILDER_TLS` | `true` | Mutual TLS to the build daemon. Must be `true` in production (guard) |
| `builder_cert_dir` | `BUILDER_CERT_DIR` | `./.data/builder-certs` | Holds `ca.pem`, `cert.pem`, `key.pem` |
| `builder_ca_pem` / `builder_cert_pem` / `builder_key_pem` | `BUILDER_CA_PEM` / `BUILDER_CERT_PEM` / `BUILDER_KEY_PEM` | empty | The same three PEMs as values (ECS secrets); when all three are set they are written into `BUILDER_CERT_DIR` (0600) |
| `build_timeout_s` | `BUILD_TIMEOUT_S` | `900` | `docker build` and `docker push`, each |
| `clone_timeout_s` | `CLONE_TIMEOUT_S` | `180` | |
| `build_concurrency` | `BUILD_CONCURRENCY` | `2` | Releases and builds one worker runs at once |
| `registry_host` | `REGISTRY_HOST` | `localhost:6250` | Images are `<registry_host>/<org slug>/<project slug>:b<n>`. With ECR: `<account>.dkr.ecr.<region>.amazonaws.com/<prefix>` |
| `registry_auth` | `REGISTRY_AUTH` | `none` | `none`, `basic` (`REGISTRY_USERNAME`, `REGISTRY_PASSWORD`) or `ecr` (a fresh authorization token per build and release; repositories created on first push with immutable tags and scan on push) |
| `registry_username` / `registry_password` | `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` | empty | For `registry_auth=basic` |
| `registry_insecure` | `REGISTRY_INSECURE` | `false` | A plain-HTTP registry (local only): server setup adds it to the server's Docker `insecure-registries`. Refused in production (guard) |

## Servers and agents

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `agent_gateway_url` | `AGENT_GATEWAY_URL` | `http://localhost:6235` | The gateway as agents on servers reach it. `https://` in production (guard): agents receive secrets over it |
| `agent_poll_wait_s` | `AGENT_POLL_WAIT_S` | `25` | Long-poll hold time |
| `agent_heartbeat_s` | `AGENT_HEARTBEAT_S` | `15` | Sent to agents at enrollment |
| `agent_offline_after_s` | `AGENT_OFFLINE_AFTER_S` | `60` | No heartbeat for this long: the server shows `offline` |
| `agent_job_ttl_s` | `AGENT_JOB_TTL_S` | `300` | Default operation expiry (release steps use their own timeout plus 30s) |
| `agent_enrollment_ttl_s` | `AGENT_ENROLLMENT_TTL_S` | `1800` | One-time enrollment token lifetime |
| `agent_binaries_dir` | `AGENT_BINARIES_DIR` | `./.data/agent-bin` | The image sets `/app/agent-bin`, where the build put both binaries |
| `enroll_rpm_per_ip` | `ENROLL_RPM_PER_IP` | `30` | |
| `ssh_connect_timeout_s` | `SSH_CONNECT_TIMEOUT_S` | `15.0` | |
| `ssh_command_timeout_s` | `SSH_COMMAND_TIMEOUT_S` | `600.0` | Per setup command (installing Docker has its own 900s). A setup older than three times this is failed by housekeeping |
| `server_allow_private` | `SERVER_ALLOW_PRIVATE` | `true` | `false` refuses servers that resolve to private or loopback addresses, judged at every SSH connection. Metadata and link-local addresses are always refused, at the API boundary and again at connect time |
| `server_ready_timeout_s` | `SERVER_READY_TIMEOUT_S` | `120` | How long setup waits for the agent to enroll |

## Proxy, certificates and releases

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `proxy_image` | `PROXY_IMAGE` | `traefik:v3.3.6` | The proxy every server runs |
| `acme_directory_url` | `ACME_DIRECTORY_URL` | `https://acme-v02.api.letsencrypt.org/directory` | Locally Pebble (`https://pebble:14000/dir`). Must be `https://` in production (guard). Let's Encrypt staging is `https://acme-staging-v02.api.letsencrypt.org/directory` |
| `acme_email` | `ACME_EMAIL` | `ops@example.com` | The ACME account email |
| `acme_ca_bundle_file` | `ACME_CA_BUNDLE_FILE` | empty | A PEM the proxy trusts to reach the ACME directory (a private ACME CA; locally Pebble's HTTPS certificate) |
| `acme_cert_duration_hours` | `ACME_CERT_DURATION_HOURS` | `2160` | The CA's certificate lifetime; Traefik derives its renewal schedule from it |
| `release_health_timeout_s` | `RELEASE_HEALTH_TIMEOUT_S` | `90` | How long a new container has to answer its health path |
| `release_keep_previous` | `RELEASE_KEEP_PREVIOUS` | `2` | Stopped containers of earlier releases kept per environment (images stay in the registry regardless) |
| `domain_check_interval_s` | `DOMAIN_CHECK_INTERVAL_S` | `600` | How often active domains' certificates are probed |
| `certificate_wait_s` | `CERTIFICATE_WAIT_S` | `90` | How long a routed domain may wait for its first certificate before it is `failed` |
| `confirmation_ttl_s` | `CONFIRMATION_TTL_S` | `900` | A prepared production release must be confirmed within this window |

## Logs, caches and the worker

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `log_stream_max_lines` | `LOG_STREAM_MAX_LINES` | `20000` | Approximate cap per build, release and setup stream |
| `runtime_log_max_lines` | `RUNTIME_LOG_MAX_LINES` | `5000` | Approximate cap per runtime stream |
| `log_stream_ttl_s` | `LOG_STREAM_TTL_S` | `604800` (7 days) | Redis lifetime of a stream, refreshed on every append |
| `dashboard_cache_ttl_s` | `DASHBOARD_CACHE_TTL_S` | `15` | The overview cache; `0` disables it |
| `worker_poll_interval_s` | `WORKER_POLL_INTERVAL_S` | `2.0` | The longest an idle worker waits before reading Postgres again |
| `worker_metrics_port` | `WORKER_METRICS_PORT` | `9464` | The worker's `/metrics` (also its Compose health check); `0` disables it |
| `login_rpm_per_ip` | `LOGIN_RPM_PER_IP` | `20` | |

## The CLI and demo seed

| Setting | Env var | Default | Notes |
| --- | --- | --- | --- |
| `admin_password` | `DEPLOYONE_ADMIN_PASSWORD` | empty | Read by `deployone create-admin` (prompts when empty) |
| `demo_password` | `DEPLOYONE_DEMO_PASSWORD` | `Demo-Owner-Pass-1` | The seeded people's password. `make env` writes a random one; `make demo`, `make e2e` and `make qa` read it from `deploy/compose/.env` |
| `demo_ssh_private_key` | `DEPLOYONE_DEMO_SSH_PRIVATE_KEY` | empty | The demo servers' private key, base64 encoded |
| `demo_github_token` | `DEPLOYONE_DEMO_GITHUB_TOKEN` | empty | The mock GitHub token (`DEPLOYONE_MOCK_GITHUB_TOKEN` in `.env`) |
| `demo_servers` | `DEPLOYONE_DEMO_SERVERS` | `edge-1=vps-1:22` | `name=host:port` pairs the seed registers |
| `demo_mock_github_url` | `DEPLOYONE_DEMO_MOCK_GITHUB_URL` | empty | Where the seed pushes sample commits |

## Local ports (`deploy/compose/.env`, `DEPLOYONE_*` prefix)

| Variable | Default | Service |
| --- | --- | --- |
| `DEPLOYONE_WEB_PORT` | 6210 | dashboard |
| `DEPLOYONE_API_PORT` | 6230 | API |
| `DEPLOYONE_GATEWAY_PORT` | 6235 | agent gateway |
| `DEPLOYONE_PG_PORT` | 6242 | Postgres |
| `DEPLOYONE_REDIS_PORT` | 6279 | Redis |
| `DEPLOYONE_FLOCI_PORT` | 6266 | Floci |
| `DEPLOYONE_REGISTRY_PORT` | 6250 | registry |
| `DEPLOYONE_BUILDER_PORT` | 6237 | build daemon (mutual TLS) |
| `DEPLOYONE_MOCK_GITHUB_PORT` | 6252 | mock GitHub |
| `DEPLOYONE_ACME_PORT` | 6215 | Pebble management |
| `DEPLOYONE_ACME_SHORT_PORT` | 6216 | Pebble with 20-minute certificates (profile `test`) |
| `DEPLOYONE_DNS_PORT` | 6255 | challtestsrv management |
| `DEPLOYONE_VPS1_SSH_PORT` / `_HTTP_PORT` / `_HTTPS_PORT` | 6222 / 6280 / 6243 | demo server `vps-1` |
| `DEPLOYONE_VPSTEST_SSH_PORT` / `_HTTP_PORT` / `_HTTPS_PORT` | 6223 / 6281 / 6244 | test server `vps-test` (profile `test`) |
| `TF_FLOCI_PORT` (environment, not `.env`) | 6296 | the throwaway Floci of `make tf-aws-on-floci` |

All are bound to `127.0.0.1`. Never 3000, 3001, 5060, 4040 or 8081, reserved by other work on
this program (8081 is only used inside the Compose network, by the gateway container).

## Production boot guard

`Settings.guard()` runs once at startup and, only when `ENVIRONMENT=production`, refuses to
boot if `Settings.problems()` finds any of the following, listing every problem in one
`RuntimeError` so an operator fixes them in one restart:

| Problem | Message |
| --- | --- |
| `SESSION_SECRET` under 32 characters, a known placeholder, or containing `not-for-production` | must be a random value of at least 32 characters |
| `KEY_MODE=local` with such a `LOCAL_MASTER_KEY` | must be random and 32+ characters (or `KEY_MODE=kms`) |
| `KEY_MODE=local` and `LOCAL_MASTER_KEY` equal to `SESSION_SECRET` | must differ |
| `DEPLOYONE_CLOUD=aws` with `AWS_ENDPOINT_URL` set | must be unset |
| `COOKIE_SECURE` not true | must be true |
| `STORAGE=local` | must be `s3` |
| `CORS_ORIGINS` contains `*` | must list origins |
| `PUBLIC_URL` not `https://` | must be https |
| `AGENT_GATEWAY_URL` not `https://` | must be https (agents receive secrets) |
| `BUILDER_TLS=false` | must be true (the build daemon is root) |
| `REGISTRY_INSECURE=true` | must be false |
| `ACME_DIRECTORY_URL` not `https://` | must be an https ACME directory |
| `REDIS_URL` empty | required |

The local stack runs with `ENVIRONMENT=development` on purpose: it uses an emulator, a
plain-HTTP registry and the ACME test CA, all of which production refuses.
