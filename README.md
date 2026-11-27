<p align="center">
  <img src="docs/assets/banner.svg" alt="Euron Open DeployOne: self-hosted git push to deploy on your own servers, with a two-step human confirmation for every production release" width="100%">
</p>

<p align="center">
  <img alt="Open source" src="https://img.shields.io/badge/open_source-%E2%9D%A4-5b46e5?style=flat">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3b82f6?style=flat"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776ab?style=flat&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-async-009688?style=flat&logo=fastapi&logoColor=white">
  <img alt="Go agent" src="https://img.shields.io/badge/agent-Go-00add8?style=flat&logo=go&logoColor=white">
  <img alt="Next.js 15" src="https://img.shields.io/badge/Next.js-15-000000?style=flat&logo=nextdotjs&logoColor=white">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/PostgreSQL-16-4169e1?style=flat&logo=postgresql&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/builds-Docker-2496ed?style=flat&logo=docker&logoColor=white">
  <img alt="Terraform" src="https://img.shields.io/badge/IaC-Terraform-7b42bc?style=flat&logo=terraform&logoColor=white">
  <img alt="AWS" src="https://img.shields.io/badge/AWS-ready-ff9900?style=flat&logo=amazonwebservices&logoColor=white">
</p>

<p align="center">
  <a href="https://github.com/euron-sde-team/euron-open-deployone/stargazers"><img alt="Star this repo" src="https://img.shields.io/github/stars/euron-sde-team/euron-open-deployone?style=social&label=Star%20this%20repo"></a>
  <a href="https://github.com/euron-sde-team/euron-open-deployone/fork"><img alt="Fork" src="https://img.shields.io/github/forks/euron-sde-team/euron-open-deployone?style=social&label=Fork"></a>
  <a href="https://github.com/euron-sde-team/euron-open-deployone/watchers"><img alt="Watch" src="https://img.shields.io/github/watchers/euron-sde-team/euron-open-deployone?style=social&label=Watch"></a>
  <br>
  <a href="https://github.com/euron-sde-team/euron-open-deployone/issues"><img alt="Open issues" src="https://img.shields.io/github/issues/euron-sde-team/euron-open-deployone?style=flat&color=5b46e5"></a>
  <a href="https://github.com/euron-sde-team/euron-open-deployone/pulls"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-34d399?style=flat"></a>
  <a href="https://github.com/euron-sde-team/euron-open-deployone/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/euron-sde-team/euron-open-deployone?style=flat&color=8b95a8"></a>
  <img alt="Runs locally with no AWS account" src="https://img.shields.io/badge/runs_locally-no_AWS_account_needed-1a1540?style=flat">
  <br>
  <a href="#built-by-the-team-behind-euron"><img alt="Built by the team behind Euron" src="https://img.shields.io/badge/built_by-Euron-4f46e5?style=flat"></a>
</p>

<p align="center">
  <b><a href="#-quickstart">Quickstart</a></b> ·
  <b><a href="#️-architecture">Architecture</a></b> ·
  <b><a href="#-explore-the-repository">Explore the repo</a></b> ·
  <b><a href="docs/api/openapi.yaml">API reference</a></b> ·
  <b><a href="#️-deploy-to-aws">Deploy</a></b> ·
  <b><a href="docs/architecture/security.md">Security</a></b> ·
  <b><a href="#-documentation">Docs</a></b>
</p>

**Euron Open DeployOne** is an open-source, MIT-licensed, self-hosted platform that
deploys your GitHub repositories to your own servers, part of the open-source initiative
of **ENGAGESPHERE TECHNOLOGY PRIVATE LIMITED**. Register any VPS over SSH, point a project
at a repository, and push: DeployOne builds a real Docker image on an isolated build
daemon, runs it on your server behind a reverse proxy that gets its own TLS certificates,
streams the build and runtime logs live, and rolls back in one click.

What it adds to that familiar loop is one hard rule:

- **Production waits for a human, twice.** A release to a production environment is
  first described exactly (commit, image digest, server, hostnames, the names of its
  variables), then confirmed by the same admin with a one-time token and a digest of that
  description. If anything changed in between, the confirmation is refused. There is no
  override, no "deploy anyway", no role that skips it, and the worker itself refuses a
  production release that did not come through it.
- **Your servers run only what they are allowed to.** A small Go agent connects out to the
  control plane, never listens, and runs only signed jobs from an allowlist of 11
  operations. There is no remote shell.
- **Builds never touch the control plane.** Every build runs on a separate Docker daemon
  reached over mutual TLS; no Docker socket is mounted anywhere in DeployOne.
- **Secrets stay secret.** Sealed at rest, never returned by the API, delivered sealed to
  the agent, and replaced with `[secret:NAME]` in every log line.

The whole stack runs on a laptop: real builds, a real registry, a stand-in VPS reached
over real SSH, and real certificates from a local ACME CA, with S3 and KMS on a local AWS
emulator provisioned by the same Terraform that deploys to AWS.

<p align="center">
  <img src="docs/assets/tour.gif" alt="Product tour: Overview, Projects, a project's environments, a live release with its build and release logs, the production confirmation, Approvals, a failed health check that left production untouched, a server's setup log, the audit log, dark mode and the phone-width layout" width="100%">
</p>

> [!NOTE]
> Everything in the tour ran for real: Docker Compose on a laptop, `docker build` on the
> isolated build daemon, images pushed to and pulled from a registry, containers started
> over SSH and the agent on a stand-in VPS, and certificates issued over ACME by Pebble
> (Let's Encrypt's test server). `make up && make demo` reproduces it.

<h3 align="center">Built by the team behind Euron</h3>

<p align="center">Euron Open DeployOne comes from the people who build these platforms. If you like how this repository is built, come and see what we build with it.</p>

<p align="center">
  <a href="https://euron.one"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/euron-dark.svg"><img src="docs/assets/brand/euron-light.svg" alt="Euron: learn the latest technologies from industry experts. Visit euron.one" width="31%"></picture></a>
  <a href="https://euronsystems.com"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/euron-systems-dark.svg"><img src="docs/assets/brand/euron-systems-light.svg" alt="Euron Systems: the SaaS platform for educators and creators. Visit euronsystems.com" width="31%"></picture></a>
  <a href="https://alphaeuron.com"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/alpha-euron-dark.svg"><img src="docs/assets/brand/alpha-euron-light.svg" alt="Alpha Euron: where school kids grow creativity and tech skills with AI. Visit alphaeuron.com" width="31%"></picture></a>
</p>

<p align="center">
  <a href="https://www.instagram.com/euron_official"><img src="https://img.shields.io/badge/Instagram-E4405F?style=flat-square&logo=instagram&logoColor=white" alt="Instagram"></a>
  <a href="https://www.linkedin.com/company/euronone/posts/"><img src="https://img.shields.io/badge/LinkedIn-0A66C2?style=flat-square&logo=linkedin&logoColor=white" alt="LinkedIn"></a>
  <a href="https://x.com/euron712"><img src="https://img.shields.io/badge/X-000000?style=flat-square&logo=x&logoColor=white" alt="X"></a>
  <a href="https://www.youtube.com/@Euron-official"><img src="https://img.shields.io/badge/YouTube-FF0000?style=flat-square&logo=youtube&logoColor=white" alt="YouTube"></a>
  <a href="https://whatsapp.com/channel/0029VaeeJwq9RZAfPW9P2l07"><img src="https://img.shields.io/badge/WhatsApp_channel-25D366?style=flat-square&logo=whatsapp&logoColor=white" alt="WhatsApp channel"></a>
</p>

---

## 📚 Table of contents

- [Why Euron Open DeployOne](#-why-euron-open-deployone)
- [At a glance](#-at-a-glance)
- [Screenshots](#️-screenshots)
- [Features](#-features)
- [Architecture](#️-architecture)
- [Tech stack](#-tech-stack)
- [Prerequisites](#-prerequisites)
- [Quickstart](#-quickstart)
- [Explore the repository](#-explore-the-repository)
- [API](#-api)
- [Configuration](#️-configuration)
- [Deploy to AWS](#️-deploy-to-aws)
- [Security model](#-security-model)
- [Testing](#-testing)
- [Documentation](#-documentation)
- [Roadmap](#️-roadmap)
- [FAQ](#-faq)
- [Contributing, security and license](#-contributing-security-and-license)

---

## 💡 Why Euron Open DeployOne

Self-hosted git push to deploy is a crowded, well-served category, and we say so plainly:
**Coolify** already does the core "push to a running app with TLS" experience very well,
free and self-hosted, with far more features (buildpacks, Compose, databases, backups,
many servers). If that is what you need, use Coolify. Dokploy is a younger alternative
with some enterprise features gated; CapRover's license terms are disputed; Dokku's web
dashboard is a paid add-on; Railway, Render and Vercel are not self-hostable.

DeployOne is narrower, and deliberately so:

- **The production gate is the product, not a setting.** None of the tools above make a
  two-step, digest-bound human confirmation a non-optional property of every production
  deploy. In DeployOne it is enforced at the API, again in the worker, and once more by a
  database constraint that forbids auto-deploy to production.
- **A small, auditable surface on your servers.** One standard-library Go binary, outbound
  only, signed jobs, an allowlist you can read in one file.
- **Builds isolated from the control plane** by construction, not by convention.
- **A clean MIT license and a free dashboard**, with nothing held back behind a paid tier.
- **A real path to AWS**: the same Terraform that runs locally on an emulator plans,
  applies, converges and destroys a full `aws-dev` environment.

## 📊 At a glance

| | |
| --- | --- |
| **Deploys** | GitHub repository with a Dockerfile, real `docker build` on an isolated daemon over mutual TLS, push to a registry (or ECR), pull by digest, health check, proxy route, previous container stopped |
| **Production gate** | Describe, then confirm with a one-time token plus a digest, same person, still admin; re-described at confirmation; no override path anywhere (tested) |
| **Servers** | Any VPS with SSH: Docker installed or started, host key pinned, agent enrolled with a one-time token, Traefik with ACME certificates |
| **Agent** | Go, standard library only, outbound long poll, Ed25519-signed jobs checked for server, expiry and replay, 11 allowed operations |
| **Safety** | Failed builds and failed health checks never touch the live release; one-click rollback; secrets sealed, never returned, redacted from every log |
| **Isolation** | Organizations scoped structurally in the repository layer; viewer, deployer and admin roles |
| **Tests** | 56 API unit, 38 web unit and 16 Go agent tests; 72 integration tests against real Postgres, Redis, Floci, a build daemon, a registry, an ACME CA and an SSH server (90% line coverage with the unit tests); 4/4 backend combinations; 11 e2e journeys; 88 browser QA page views, 0 problems |
| **Infrastructure** | 10 Terraform modules, 3 environments (local-floci, aws-dev, aws-prod), checkov 370 passed and 0 failed, a full aws-dev apply, re-plan and destroy against a throwaway Floci (211 resources added, nothing added or replaced on re-plan, 207 destroyed) |
| **License** | MIT |

## 🖼️ Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/01-overview.png" alt="Overview with releases over time and live environments"><br><sub><b>Overview.</b> Releases over 14 days, what is live, what waits for approval.</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/02-projects.png" alt="Projects with their environments"><br><sub><b>Projects.</b> Every environment and what it runs right now.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/03-project.png" alt="A project's environments, domains and variables"><br><sub><b>A project.</b> Environments, domains, variables and secrets, recent releases.</sub></td>
    <td><img src="docs/assets/screenshots/04-release-logs.png" alt="A live production release with its build and release logs"><br><sub><b>A release.</b> Every step and the real build log, streamed live.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/05-production-confirm.png" alt="Step 2 of 2 of a production release"><br><sub><b>Production, step 2 of 2.</b> Exactly what will run, confirmed by the person who asked.</sub></td>
    <td><img src="docs/assets/screenshots/06-approvals.png" alt="Approvals with a pending production release"><br><sub><b>Approvals.</b> Pending production releases, and who may confirm each.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/07-failed-health-check.png" alt="A release that failed its health check"><br><sub><b>A failed health check.</b> Never routed; the previous release kept serving.</sub></td>
    <td><img src="docs/assets/screenshots/08-server-setup.png" alt="A server's setup log"><br><sub><b>A server.</b> Set up over SSH, step by step, agent online.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/09-settings-audit.png" alt="The audit log"><br><sub><b>Audit log.</b> Requested, confirmed, executed: every step on record.</sub></td>
    <td><img src="docs/assets/screenshots/10-project-dark.png" alt="A project in dark mode"><br><sub><b>Dark mode.</b> Every page, dark and light.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screenshots/11-overview-phone.png" alt="Overview at phone width" width="60%"><br><sub><b>Responsive.</b> Down to phone width.</sub></td>
    <td></td>
  </tr>
</table>

## ✨ Features

| Area | What you get |
| --- | --- |
| **Servers** | Register over SSH with a generated or pasted key; setup streams live: OS detection, Docker install or start, health check, agent install and enrollment, reverse proxy. Host keys pinned on first use. `install.sh` for a manual install |
| **Projects and environments** | One repository per project, any number of environments (production, staging, preview), each with its server, branch, container port, health path and hostnames |
| **Builds** | Clone of the exact commit, `docker build` with build-time variables, push, digest recorded; a failed build never reaches a server |
| **Releases** | Pull by digest, start on a loopback port, health check, route, TLS probe, stop the previous container; push-to-deploy for non-production environments |
| **Production confirmation** | Described exactly, confirmed with a one-time token and a digest by the same admin, re-described before running; pending releases in Approvals |
| **Domains and TLS** | Generated hostnames per environment plus custom domains; certificates issued and renewed over ACME (Let's Encrypt in production) |
| **Live logs** | Build, release, runtime and server setup logs over WebSockets, secrets redacted |
| **Rollback** | One click back to a previous release; the proxy re-points and the failed container stops |
| **Variables and secrets** | Per environment, sealed at rest; secrets write-only, never build arguments |
| **Teams** | Organizations, viewer, deployer and admin roles, instance administrators, an append-only audit log |
| **Dashboard** | Overview, Projects, Deployments, Approvals, Servers, Settings (team, GitHub, audit log), System. Dark and light, phone width |
| **API** | Everything the dashboard does, under `/api/v1`, OpenAPI documented |
| **CLI** (`deployone`) | `serve`, `gateway`, `worker`, `migrate`, `revision`, `create-admin`, `seed`, `openapi`, `mockgithub` |

## 🏗️ Architecture

<p align="center">
  <img src="docs/assets/diagrams/architecture.svg" alt="Architecture: the web app calls the API; the API and the worker share PostgreSQL, Redis and object storage; the worker builds on an isolated daemon and pushes to a registry; agents on your servers poll the agent gateway for signed jobs; Traefik on each server serves your containers with ACME certificates" width="100%">
</p>

Four processes share one codebase: the **API** (dashboard and webhooks), the **agent
gateway** (the only endpoint agents talk to), the **worker** (SSH setup, builds and
releases, claiming jobs from Postgres and woken through Redis) and the **web** app. The API
is packaged by domain (`servers`, `agents`, `gateway`, `github`, `projects`, `variables`,
`builds`, `deployments`, `confirmations`, `domains`, `logs`, `orgs`, `audit`), each
following router to service to repository. See [HLD.md](docs/architecture/HLD.md),
[LLD.md](docs/architecture/LLD.md) and [data-model.md](docs/architecture/data-model.md).

<p align="center">
  <img src="docs/assets/diagrams/production-release.svg" alt="A production release: prepared and described exactly, confirmed by the same admin with a token and digest, re-described, and only then released" width="100%">
</p>

## 🧰 Tech stack

| Layer | Choice |
| --- | --- |
| Control plane | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 async, Alembic, asyncssh, docker-py |
| Server agent | Go 1.24, standard library only, static binaries for amd64 and arm64 |
| Database | PostgreSQL 16 (state, job claims, audit log) |
| Cache, wake-ups, live logs | Redis 7 (caches, rate limits, wake lists, Streams) |
| Frontend | Next.js 15 App Router, React 19, TypeScript strict, Tailwind, TanStack Query |
| On your servers | Docker Engine, Traefik v3 with ACME |
| Infrastructure as code | Terraform: network, database, cache, storage, KMS, secrets, ECR, build host, ECS service, observability |
| Local AWS | Floci (MIT), provisioned by the same Terraform modules as production |
| Tests | pytest, go test, Vitest, Playwright, Puppeteer browser QA |

## 📋 Prerequisites

| Tool | Version | Used for |
| --- | --- | --- |
| [Docker](https://docs.docker.com/get-docker/) with Compose v2 | 24+ | The local stack (the build daemon and the stand-in VPS run privileged) |
| [uv](https://docs.astral.sh/uv/) | latest | Running the API tests outside Docker |
| [Node.js](https://nodejs.org/) | 22 LTS | The web app, e2e and QA outside Docker |
| [pnpm](https://pnpm.io/) | 9 (`corepack enable`) | The web app and e2e package manager |
| [Go](https://go.dev/dl/) | 1.24 (optional) | The agent; the Makefile uses a pinned container otherwise |
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.16+ (optional) | Only for deploying to AWS (local runs use a pinned container) |

Give Docker at least 4 CPUs, 8 GB of memory and 30 GB of disk: the stack builds images.

## 🚀 Quickstart

```bash
git clone https://github.com/euron-sde-team/euron-open-deployone.git
cd euron-open-deployone

make env     # generate deploy/compose/.env with random local secrets and a demo SSH key
make up      # Postgres, Redis, Floci (Terraform-provisioned), the build daemon, a registry,
             # mock GitHub, the ACME test CA, a stand-in VPS, api, gateway, worker, web
make demo    # Northwind Labs: the VPS set up over SSH, real builds, live releases
```

| Open | As |
| --- | --- |
| http://localhost:6210 | `priya.raman@northwind.example` (admin), `daniel.okafor@northwind.example` (deployer) or `lena.fischer@northwind.example` (viewer), with the `DEPLOYONE_DEMO_PASSWORD` value from `deploy/compose/.env` |
| http://localhost:6230/docs | The API's interactive docs |
| https://shop.northwind.test:6243 | The demo storefront, served by the stand-in VPS (see the [quickstart guide](docs/guides/quickstart-local.md) for resolving the name and trusting the local CA) |

`make down` stops everything and deletes the local data.

[Full local guide](docs/guides/quickstart-local.md) ·
[Run locally against real AWS](docs/guides/local-with-aws.md) ·
[Troubleshooting](docs/guides/troubleshooting.md)

## 🧭 Explore the repository

```text
euron-open-deployone/
├── apps/
│   ├── api/                  FastAPI control plane, gateway and worker
│   │   └── src/deployone/
│   │       ├── core/              config, db, scope (tenant scoping), queue, locks, sealing, storage
│   │       ├── servers/           SSH setup, install script, server health
│   │       ├── agents/            signed job envelopes, the operation allowlist
│   │       ├── gateway/           the agent-facing API (enroll, poll, results, logs)
│   │       ├── github/            repositories, webhooks (HMAC)
│   │       ├── projects/          projects and environments
│   │       ├── variables/         sealed variables and secrets
│   │       ├── builds/            clone, docker build, push
│   │       ├── deployments/       releases, rollback, the release state machine
│   │       ├── confirmations/     the two-step production gate
│   │       ├── domains/           hostnames, routes, certificates
│   │       ├── logs/              Redis Streams, redaction, WebSockets
│   │       ├── orgs/  auth/  audit/  dashboard/  system/
│   │       └── demo/  mockgithub/ the `deployone seed` demo and the local GitHub stand-in
│   ├── agent/                Go server agent (standard library only)
│   └── web/                  Next.js dashboard
├── e2e/                      Playwright journeys
├── infra/terraform/          modules/ + envs/{local-floci,aws-dev,aws-prod}
├── infra/docker/             Dockerfiles (control plane, web, stand-in VPS, test CA)
├── deploy/compose/           compose.yaml, compose.floci.yaml, compose.aws.yaml
├── docs/                     architecture, ADRs, guides, OpenAPI
└── scripts/                  test matrix, Terraform on Floci, sanitization, Puppeteer QA
```

**Where to start reading:**

| To understand | Read |
| --- | --- |
| How production is gated | `confirmations/service.py` and `confirmations/payload.py`, then [confirmations.md](docs/architecture/confirmations.md) |
| How a release runs | `deployments/release.py`, then [HLD.md](docs/architecture/HLD.md) |
| What the agent may do | `apps/agent/internal/ops`, `agents/signing.py`, then [agent.md](docs/architecture/agent.md) |
| How a server is set up | `servers/setup.py` and `servers/scripts.py` |
| How a build stays isolated | `builds/builder.py`, then [ADR-0003](docs/architecture/adr/0003-isolated-build-daemon-mutual-tls.md) |
| How tenants are kept apart | `core/scope.py`, then [security.md](docs/architecture/security.md) |

The [walkthrough](docs/guides/walkthrough.md) tours the dashboard page by page.

## 🔌 API

The [OpenAPI reference](docs/api/openapi.yaml) is exported from the FastAPI app
(`make openapi`) and a unit test fails if it drifts.

```bash
# Step 1: describe a production release (nothing runs yet)
curl -s -b cookies.txt -X POST http://localhost:6230/api/v1/confirmations \
  -H "Content-Type: application/json" \
  -d '{"kind": "deploy", "environment_id": "<production env id>", "build_id": "<build id>"}'
# returns the exact description, its "digest" and a one-time "confirm_token"

# Step 2: the same admin confirms with exactly that token and digest
curl -s -b cookies.txt -X POST http://localhost:6230/api/v1/confirmations/<id>/begin \
  -H "Content-Type: application/json" -d '{"confirm_token": "<token>", "digest": "<digest>"}'
```

## ⚙️ Configuration

Every setting comes from the environment and is validated at boot. With
`ENVIRONMENT=production` DeployOne refuses to start on unsafe settings and lists them all:
development secrets, plain HTTP public or agent gateway URLs, a build daemon without TLS,
an insecure registry, local storage, insecure cookies, a wildcard CORS origin, a non-HTTPS
ACME directory. See the [configuration reference](docs/guides/configuration.md).

## ☁️ Deploy to AWS

```bash
cd infra/terraform/envs/aws-dev
cp terraform.tfvars.example terraform.tfvars   # region, hostnames, certificate, ACME email
terraform init && terraform apply -target=module.ecr   # push the images, then:
terraform apply
```

This provisions a VPC, RDS PostgreSQL, ElastiCache, S3 and KMS, an isolated EC2 build host
(Docker over mutual TLS, certificates in Secrets Manager), ECR, and ECS Fargate services for
the API, the agent gateway, the worker and the web app behind one load balancer, with
CloudWatch alarms. Nothing is ever applied to a real AWS account by this repository's own
verification: `aws-dev` and `aws-prod` are validated, linted, scanned with checkov, and
`aws-dev` is applied, re-planned and destroyed against a throwaway Floci emulator. See
[deploy to AWS](docs/guides/deploy-aws.md).

## 🔐 Security model

- **One way into production**: describe, then confirm with a token and a digest; refused
  if anything changed; direct deployments and rollbacks answer `confirmation_required`;
  the worker refuses the rest.
- **Signed, allowlisted jobs**: the agent verifies every job against the key pinned at
  enrollment, its own server id, an expiry and a replay set, and runs only 11 operations.
- **Isolated builds** on a daemon reached over mutual TLS.
- **Sealed secrets**: AES-256-GCM locally or AWS KMS, bound to their record, never
  returned, delivered sealed, redacted from logs.
- **Structural tenant scoping** in the repository layer; another organization's resource
  answers 404.
- **Append-only audit log**, enforced by a database trigger.

Full design in [security.md](docs/architecture/security.md) and
[threat-model.md](docs/architecture/threat-model.md).

## 🧪 Testing

| Suite | What it proves | Run |
| --- | --- | --- |
| Unit, API (56 tests) | Sealing, scoping helpers, the production guard, signing, redaction, payload digests, install script, SSH host vetting, ECR and builder TLS, the CLI and OpenAPI drift | `make test` |
| Unit, web (38 tests) and agent (16 Go tests) | Dashboard logic; the agent's envelope checks (signature, server, expiry, replay), operation allowlist and route ownership | `make test` |
| Integration (72 tests, 90% coverage together with the unit tests) | The API, gateway and worker against real Postgres, Redis, Floci, an isolated build daemon, a registry, Pebble and a test server over SSH: every endpoint, tenant isolation, roles, 23 tests of the production gate including that no override path exists, and the real flow behind the acceptance criteria (build, release, HTTPS certificate and renewal, failed builds and health checks, rollback, redaction) | `make test-integration` |
| Test matrix (4/4 combinations, 72/72 each) | The integration suite under `storage=local\|s3` x `key_mode=local\|kms` | `make test-matrix` |
| Browser (11 e2e journeys) | Sign in, server registration over SSH, a staging deploy with live logs served over HTTPS, the two-step production release and Approvals, rollback, a domain with a real certificate, push to deploy, roles and the audit log, and the seeded demo working end to end (A13), run against the Floci stack | `make e2e` |
| Browser QA (88 page views, 0 problems) | Every page, light and dark, desktop and phone, as admin, deployer, viewer and instance administrator; console errors, failed requests, broken images, overflow and content clipped at the screen edge | `make qa` |
| Infrastructure | `terraform validate` (3 environments), tflint, checkov (370 passed, 0 failed), a full `aws-dev` apply, re-plan and destroy against a throwaway Floci (211 added, 0 added or replaced on re-plan, 207 destroyed) | `make tf-validate tf-lint tf-security tf-aws-on-floci` |

[Testing guide](docs/guides/testing.md)

## 📖 Documentation

| Architecture | Guides |
| --- | --- |
| [High-level design](docs/architecture/HLD.md) | [Quickstart (local)](docs/guides/quickstart-local.md) |
| [Low-level design](docs/architecture/LLD.md) | [Local against real AWS](docs/guides/local-with-aws.md) |
| [Data model](docs/architecture/data-model.md) | [Deploy to AWS](docs/guides/deploy-aws.md) |
| [The production confirmation](docs/architecture/confirmations.md) | [Configuration reference](docs/guides/configuration.md) |
| [The agent](docs/architecture/agent.md) | [Operations runbook](docs/guides/operations.md) |
| [Security](docs/architecture/security.md) · [Threat model](docs/architecture/threat-model.md) | [Testing](docs/guides/testing.md) · [Troubleshooting](docs/guides/troubleshooting.md) |
| [Decision records](docs/architecture/adr/) · [API reference (OpenAPI)](docs/api/openapi.yaml) | [Walkthrough](docs/guides/walkthrough.md) |

## 🗺️ Roadmap

- Buildpacks (deploy a repository without a Dockerfile)
- Docker Compose applications and managed databases
- Several servers per environment, and zero-downtime blue-green switching
- GitLab and Bitbucket; Slack and email notifications
- Approval by a second person (four-eyes) as an option on top of the two-step confirmation
- A command-line client
- Single sign-on

Have an idea? [Open a feature request](https://github.com/euron-sde-team/euron-open-deployone/issues/new/choose).

## ❓ FAQ

<details>
<summary><b>Do I need an AWS account to try it?</b></summary>

No. `make up` runs everything locally, including S3 and KMS on an emulator provisioned by
the same Terraform modules as production. You do not need a VPS either: the stack starts
a stand-in VPS container that DeployOne reaches over real SSH.
</details>

<details>
<summary><b>Can an admin skip the confirmation in an emergency?</b></summary>

No. That is the point. A rollback of production goes through the same two steps, which
take seconds when you are the person who asked. See
[ADR-0002](docs/architecture/adr/0002-two-step-confirmation-bound-to-digest.md).
</details>

<details>
<summary><b>Does my repository need a Dockerfile?</b></summary>

Yes, in 0.1.0. Buildpacks are on the roadmap.
</details>

<details>
<summary><b>What does DeployOne install on my server?</b></summary>

Docker (if it is not there), the `deployone-agent` binary as a service, and a Traefik
container for routing and certificates. The agent opens no port; it polls the control
plane over HTTPS.
</details>

<details>
<summary><b>Should I use this instead of Coolify?</b></summary>

If you want the broadest self-hosted platform, Coolify is the stronger choice today.
DeployOne is for teams that want a small, auditable deploy path where production releases
always require an explicit, recorded human confirmation.
</details>

## 🤝 Contributing, security and license

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Report security issues privately as described in
[SECURITY.md](SECURITY.md).

Released under the [MIT License](LICENSE). Copyright (c) 2026 ENGAGESPHERE TECHNOLOGY
PRIVATE LIMITED and the Euron Open DeployOne contributors.

<p align="center">
  If Euron Open DeployOne saves you time, <b><a href="https://github.com/euron-sde-team/euron-open-deployone/stargazers">⭐ star the repository</a></b>.
</p>
