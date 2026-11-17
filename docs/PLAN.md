# Euron Open DeployOne: Plan

## Purpose

A developer connects their own server, points DeployOne at a GitHub repository, and
clicks deploy. DeployOne builds a real Docker image, runs it, attaches a domain with a
real Let's Encrypt certificate, and gives live logs, all without the developer writing
Nginx config, a Dockerfile, or a CI pipeline by hand. The hard guarantee: a deploy to a
production environment cannot happen without a second, explicit, auditable human
confirmation of exactly what will run, where, with no override path anywhere, the same
discipline this program already applies to DBPilot's writes and InfraPilot's
infrastructure changes.

## Comparable products

Honest market position (researched 2026-11-17, not assumed): this category is not an
open niche the way most of this program's prior picks were.

| Product | License | Self-hosted, free, git-to-deploy? |
| --- | --- | --- |
| Coolify | Apache-2.0 core | Yes, genuinely feature-complete in the self-hosted edition; actively maintained, ~61k stars. Coolify Cloud is a paid *managed dashboard*, not a feature gate on the OSS version. |
| Dokploy | Apache-2.0 core, `/proprietary` carve-out | Yes for the core deploy flow; Enterprise features (SSO, SCIM, audit logs, custom roles) are gated. Smaller, newer, pre-1.0. |
| CapRover | Apache-2.0 plus disputed added terms (2023) | Core deploy flow is free, but the license terms are contested and development has slowed relative to Coolify/Dokploy. |
| Dokku | MIT | CLI-only core, no built-in web dashboard; the official dashboard (Dokku Pro) is a paid, internet-license-gated add-on. |
| Portainer | zlib (Community Edition) | A container-management UI, not a git-to-deploy platform; GitOps *automation* (auto-sync, stored credentials) is Business-only. |
| Railway, Render, Vercel | Closed source | Not self-hostable at any tier. |

**The honest whitespace**: Coolify already does the core "git push to a deployed app
with SSL" experience well, free and self-hosted. DeployOne is not a claim to be the
better choice in this category. Its actual differentiators are narrower and real: a
free built-in dashboard where Dokku charges for one, a clean unambiguous license where
CapRover's is disputed, and, the flagship feature, treating a two-step human-approval
gate for production deploys as a first-class, non-optional safety property, which none
of Coolify, Dokploy, CapRover, or Portainer make a core feature of their deploy flow.

## Acceptance criteria (0.1.0)

1. **A1**: a developer registers a server over SSH, DeployOne verifies connectivity and
   installs/health-checks Docker on it, in under the blueprint's own target of "no
   manual Docker/Nginx/SSL configuration."
2. **A2**: connecting a GitHub repository and selecting a branch, then triggering a
   deploy, clones the repo, builds a real Docker image (not a simulated/fake build step),
   and runs the resulting container on the registered server.
3. **A3**: a production-environment deploy requires a second, explicit confirmation
   step from the same person who requested it: a one-time token plus a content digest
   of exactly what will deploy (image, tag, environment, target server), reusing
   DBPilot's confirmations pattern (`create` describes and stores a hashed token plus
   digest with no side effect yet; `begin` requires the same person to send back a
   matching token and digest, row-locked against a double submit; `finish` records the
   real outcome). There is no override, no "deploy anyway" path, anywhere in 0.1.0 for
   a production-environment deploy.
4. **A4**: a custom domain attached to a deployed application gets a real Let's Encrypt
   certificate issued and renewed automatically, verified by actually fetching the
   deployed URL over HTTPS.
5. **A5**: build and runtime logs stream live to the dashboard during and after a
   deploy, from the real build process and the real running container, not a canned
   demo feed.
6. **A6**: a failed deployment (a build error, a failing health check) does not replace
   or destroy the last known-good running release; the previous version keeps serving
   traffic.
7. **A7**: one-click rollback to a previous deployment is a real operation that
   re-points the reverse proxy and stops the failed container, verified by fetching the
   URL and confirming the previous version's response.
8. **A8**: environment variables and secrets are stored encrypted at rest and never
   appear in plaintext in build or runtime logs.
9. **A9**: the server agent (the component that runs on the developer's own VPS) only
   accepts narrowly-scoped, authenticated operations from the control plane; there is no
   general-purpose unauthenticated remote command execution endpoint anywhere.
10. **A10**: organizations, projects, and servers are fully isolated, structurally, at
    the repository layer, per this program's standing convention.
11. **A11**: multiple users can collaborate on one project with role-based permissions
    (a non-admin cannot register servers or approve production deploys).
12. **A12**: the entire system, control plane and server agent, runs with no external
    paid dependency, Docker Compose locally, one documented install command for the
    agent on a real or demo VPS.
13. **A13**: the demo seed deploys a real sample application end to end (clone, build,
    run, domain, SSL in the local Floci-backed environment) so the dashboard shows a
    genuinely working deployment, not empty state.

## Scope for 0.1.0

In scope (the blueprint's own Phase 1, plus the approval-gate flagship feature pulled
forward ahead of its later phases since it is the differentiator):

- Server registration over SSH, Docker install/health check, server labels.
- GitHub integration (repository and branch selection), webhook-triggered deploys.
- Dockerfile-based build (real `docker build`, not buildpacks, in 0.1.0), build
  isolated from the control plane in its own worker.
- The two-step production-deploy confirmation gate (A3), reusing DBPilot's
  `confirmations` service design directly.
- Live build and runtime logs (streamed, not polled-and-replayed).
- Domain attachment with automatic Let's Encrypt SSL via Traefik or Caddy as the
  reverse proxy.
- Deployment history and one-click rollback.
- Environment variables and encrypted secrets per environment
  (development/staging/production).
- Multi-provider AI is not part of 0.1.0's scope (DeployOne has no AI feature in the
  blueprint's Phase 1; an AI "explain this failed build" feature, if ever added, is
  Roadmap).
- Organizations, projects, roles (admin, deployer, viewer), audit log.
- Web dashboard: Overview, Servers, Projects, Deployments, Settings, with a focused
  "Approvals" view for pending production-deploy confirmations.
- A lightweight Go server agent (the one place Go is used in this program, because the
  agent must be a small, dependency-free, cross-platform binary that runs unattended on
  a user's own VPS, a genuinely different constraint from the control plane).

Roadmap (explicitly out of 0.1.0, per the blueprint's own Phase 2 to 4): automatic
framework detection and buildpacks (Dockerfile-only in 0.1.0), Docker Compose
multi-container deploys, one-click database provisioning, application templates, a
visual Compose editor, backups, multi-server distribution for one project, private
container registry, a public API/CLI beyond what the dashboard itself calls, GitLab
integration (GitHub only in 0.1.0), Slack/Discord notifications, Kubernetes support,
blue-green and canary deployment strategies, SSO.

## Architecture

Control plane (FastAPI, package by domain): `auth/`, `orgs/`, `projects/`, `servers/`
(registration, SSH key management, agent registration), `repositories/` (GitHub
connection, webhook handling), `deployments/` (orchestration, build trigger, rollback),
`confirmations/` (the two-step gate, adapted directly from DBPilot's `confirmations/`
package), `domains/` (DNS/SSL state), `secrets/` (sealed storage), `audit/`.

Server agent: a small Go binary installed on each registered server, communicating
outbound-only and authenticated to the control plane, executing only narrowly-scoped
operations (pull image, run container, report health, tail logs) that the control plane
explicitly requests, never accepting arbitrary commands.

Build worker: isolated from the control plane process, runs `docker build` against a
cloned repository in a throwaway workspace, streams output back.

Reverse proxy: Traefik (or Caddy) on each registered server, configuration generated by
the agent from the control plane's desired state, handling Let's Encrypt issuance.

Storage: PostgreSQL for all relational state; Redis for the build/deploy job queue
(background workers, the program's own FastAPI-native pattern, not Celery).

## Data model

organizations, users, memberships, projects, servers, server_agents, repositories,
environments, deployments, build_logs, confirmations (shared shape with DBPilot's),
domains, environment_variables, secrets, audit_logs.

## API surface

`POST /api/v1/servers`, `GET /api/v1/servers/{id}/health`, `POST /api/v1/projects`,
`POST /api/v1/projects/{id}/repository`, `POST /api/v1/deployments`,
`GET /api/v1/deployments/{id}/logs` (WebSocket), `POST /api/v1/deployments/{id}/rollback`,
`POST /api/v1/confirmations`, `POST /api/v1/confirmations/{id}/begin`,
`POST /api/v1/domains`, `GET /api/v1/audit`.

## Screens

Overview, Servers, Projects, Deployments (with live logs and rollback), Approvals
(pending production-deploy confirmations), Settings (team, roles, secrets, domains).

## Test plan

Unit tests for the build pipeline, the confirmation gate (token/digest mismatch,
expiry, double-submit, wrong-person), the agent's scoped-operation whitelist. Integration
tests against real Postgres/Redis/Floci in Docker, plus a real local Docker-in-Docker
build and deploy in the demo/e2e environment. E2E (Playwright): register a server,
connect a repo, trigger a deploy, confirm a production deploy through the gate, watch
live logs, attach a domain, roll back. Terraform validate/tflint/checkov across
local-floci/aws-dev/aws-prod, plus tf-aws-on-floci.

## Ports (project #22, base 4000 + 22*100 = 6200)

web 6210, api 6230, postgres 6242, redis 6279, floci 6266, mailpit 6225, agent gateway
6235, registry 6250, tf-aws-on-floci 6296.
