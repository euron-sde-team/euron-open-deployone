# Quickstart (local)

This gets you a running DeployOne control plane, a stand-in VPS registered over real SSH,
real Docker builds and releases on it behind a real Traefik with real ACME certificates, and
a production release waiting for your confirmation. No AWS account and no host dependency
beyond Docker.

## Prerequisites

- Docker with Compose v2, able to run privileged containers (the build daemon and the
  stand-in VPS each run their own Docker Engine).
- `openssl` and `ssh-keygen` for `make env` (both ship with macOS and Linux; without
  `ssh-keygen` the key pair is generated in a container).
- `curl` to try the deployed apps and the API (and `jq` for the API example below).
- Nothing else. Postgres, Redis, Floci (the AWS emulator), the registry, the build daemon,
  the mock GitHub, Pebble (Let's Encrypt's ACME test server) and its DNS, the stand-in VPS,
  the API, the agent gateway, the worker and the dashboard all run as Compose services.
  `uv` and `pnpm` are only needed to run the test suites outside containers.

## 1. Generate local secrets

```sh
make env
```

Writes `deploy/compose/.env` (gitignored, mode 0600) once, with random values for
`SESSION_SECRET` and `LOCAL_MASTER_KEY`, the demo password, the mock GitHub token, and an
Ed25519 SSH key pair for the demo servers (the public half is authorized on the stand-in VPS,
the private half is what `make demo` registers it with). It never overwrites an existing
file; delete it to regenerate.

## 2. Start the stack

```sh
make up
```

Builds the images and brings everything up on emulated AWS: Floci starts, a one-shot
`terraform` container applies `infra/terraform/envs/local-floci` to it (the objects bucket
and the KMS key), `migrate` runs, then the API, the gateway and the worker start with
`STORAGE=s3` and `KEY_MODE=kms` against Floci. It waits until every service is healthy and
prints:

```
  dashboard     http://localhost:6210
  api docs      http://localhost:6230/docs
  agent gateway http://localhost:6235
  mock GitHub   http://localhost:6252
```

| Service | Local port |
| --- | --- |
| web (dashboard) | 6210 |
| api | 6230 |
| agent gateway | 6235 |
| postgres | 6242 |
| redis | 6279 |
| floci (AWS emulator) | 6266 |
| registry | 6250 |
| build daemon (mutual TLS) | 6237 |
| mock GitHub | 6252 |
| ACME test CA management (Pebble) | 6215 |
| ACME test CA with short certificates (profile `test`) | 6216 |
| test DNS management (challtestsrv) | 6255 |
| demo server `vps-1`: SSH, HTTP, HTTPS | 6222, 6280, 6243 |
| test server `vps-test` (profile `test`): SSH, HTTP, HTTPS | 6223, 6281, 6244 |

All are bound to `127.0.0.1` and overridable in `deploy/compose/.env` (see
[configuration.md](configuration.md)). The first `make up` takes a few minutes (image builds).

## 3. Seed the demo

```sh
make demo
```

Runs `deployone seed` inside the `api` container. Nothing is inserted as a finished
deployment: the seed creates **Northwind Labs**, registers `edge-1` (the `vps-1` container)
over SSH, so the worker starts Docker, installs the agent and Traefik, connects the mock
GitHub, creates two projects (Storefront with staging and production, Status page with
staging) with variables, secrets and a custom domain, and then drives real builds and
releases through the same services the API uses:

- Storefront staging: build #1 live; a signed push webhook releases #2; #2 promoted to
  production through the two-step confirmation; a push whose container never turns healthy
  fails while #2 keeps serving; a fix goes live.
- Status page staging: #1 live; a push whose Dockerfile does not build; a fix; a rollback to #1.
- One more production release of the latest Storefront build, prepared and left pending, so
  **Approvals** has something waiting.

It takes a few minutes and prints the logins (the password is `DEPLOYONE_DEMO_PASSWORD` from
`deploy/compose/.env`):

```
  Demo logins (password for all three): <DEPLOYONE_DEMO_PASSWORD>
    admin     Priya Raman     priya.raman@northwind.example
    deployer  Daniel Okafor   daniel.okafor@northwind.example
    viewer    Lena Fischer    lena.fischer@northwind.example
```

`make demo` also creates an instance administrator, `qa-instance-admin@northwind.example`
with the same password, for **Admin, System**. The seed is idempotent: a second run finds the
organization and prints the logins again.

Sign in at [http://localhost:6210](http://localhost:6210).

## 4. Open a deployed app over HTTPS

The demo apps answer on the stand-in VPS's HTTPS port (6243) under `*.apps.northwind.test`
and `shop.northwind.test`, with certificates Traefik obtained from Pebble over ACME. Fetch
Pebble's root certificate, then ask for an app by name:

```sh
curl -sk https://localhost:6215/roots/0 > /tmp/pebble-root.pem
curl --cacert /tmp/pebble-root.pem \
  --resolve staging-storefront.apps.northwind.test:6243:127.0.0.1 \
  https://staging-storefront.apps.northwind.test:6243/
```

Other hostnames from the seed: `production-storefront.apps.northwind.test`,
`shop.northwind.test` (production's custom domain), `staging-status-page.apps.northwind.test`.
Pebble creates a new root each time it starts, so fetch it again after a restart.

## 5. Release to production

As Priya, open **Projects, Storefront**, and on the production environment choose
**Release to production**. Step 1 prepares the release: you see the image digest, the commit,
the target server, every hostname, and the variable and secret names that will be used.
Nothing has run yet. Step 2 confirms it with the one-time token and the digest. Then watch the
release log live on the deployment page.

Try the shortcut from the API and watch it refuse:

```sh
TOKEN=$(curl -s http://localhost:6230/api/v1/auth/login -H 'content-type: application/json' \
  -d '{"email":"priya.raman@northwind.example","password":"<DEPLOYONE_DEMO_PASSWORD>"}' | jq -r .session_token)
curl -s http://localhost:6230/api/v1/deployments -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"environment_id":"<production environment id>"}'
# {"error":{"code":"confirmation_required", ...}}
```

## Next steps

- [walkthrough.md](walkthrough.md): a tour of every screen.
- [configuration.md](configuration.md): every setting.
- [testing.md](testing.md): running the suites yourself.
- `make logs SERVICE=worker` to watch builds and releases; `make ps` for stack status.
- `make down` stops the stack **and deletes its data** (Postgres, objects, registry, build
  daemon, the stand-in VPS's Docker, Floci and Terraform state).
