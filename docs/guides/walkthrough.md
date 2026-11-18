# Walkthrough

A tour of the dashboard against the seeded demo stack (`make up && make demo`). Sign in at
[http://localhost:6210](http://localhost:6210) as `priya.raman@northwind.example` (admin);
the password is the `DEPLOYONE_DEMO_PASSWORD` value `make demo` printed. Sign in later as
`daniel.okafor@northwind.example` (deployer) and `lena.fischer@northwind.example` (viewer) to
see what each role can and cannot do.

The navigation has two groups: **Ship** (Overview, Projects, Deployments, Approvals) and
**Run** (Servers, Settings), plus **Admin, System** for instance administrators.

## Overview

Counts for the organization (servers ready, projects, live environments, deployments this
week, release success over 7 days, the median time from request to live, domains with TLS,
releases awaiting confirmation), a 14-day bar chart of releases that went live or failed, and
the most recent deployments. The counts are cached for 15 seconds and dropped the moment a
release finishes ([HLD.md](../architecture/HLD.md), caching).

## Servers

`edge-1` is the demo's stand-in VPS, registered over real SSH by `make demo`. A server's page
shows how DeployOne reached it (host, user, the pinned host key fingerprint), the agent
(enrolled, online, version, last heartbeat), Docker health (from the last heartbeat, or live
from the agent on request), the environments on it, and its setup log step by step.

Adding a server (admins) asks for a name, address, SSH port and user, and optionally a private
key, a base domain and labels. Without a key, DeployOne generates one and shows **Step 1: authorize
DeployOne's key** with a ready-to-paste `authorized_keys` command; then **Verify and install**
connects over SSH, installs or starts Docker, installs the agent and the proxy, and streams
every step live. **Or install with one command** gives a one-line `curl ... | sh` to run as
root on the server instead (A12).

## Projects

**Storefront** and **Status page**, one GitHub repository each. A project's page has:

- **Environments**: one card per environment (kind, branch, server, container port, health
  path, deploy on push, its hostnames, the live release). Storefront has `staging` (deploys
  on push) and `production` (never does). Deployers and admins deploy development and staging
  from here; production shows **Release to production** (admins).
- **Variables**: per environment, plain variables (shown) and secrets (never shown again
  after saving, only their names). A plain variable can be marked **Build argument**; a secret
  cannot. Every value is sealed at rest (A8).
- **Domains**: custom hostnames and their certificate state (`pending`, `issuing`, `active`
  with issuer and expiry, or `failed` with the reason). `shop.northwind.test` is production's
  domain in the demo (A4).
- **History** and **Builds**: every release and every build of the project. Each build is an
  immutable image in the registry, releasable to any environment.
- **Repository**: the connected repository, its Dockerfile path and build context, and
  whether the push webhook is active.

## Deployments

Every release, newest first: number, project, environment, build and commit, who or what
started it (a person, a push, a confirmation), and the outcome. The demo's history shows a
first release, a push, a production promotion, a release that failed its health check while
the previous one kept serving (A6), a build error, and a rollback (A7).

A deployment's page shows **Steps on the server** (each signed operation the agent ran, with
its result), the URLs it answers on, and three live logs: **Build log** (the real `docker
build` and push), **Release log** (each release step) and **Runtime log** (the container's
stdout and stderr, shipped by the agent). Secrets appear as `[secret:NAME]` (A5, A8). An earlier
release that was live before offers **Roll back**; in production that opens a rollback
confirmation instead.

## Releasing to production

On Storefront's production environment, **Release to production** opens a two-step dialog:

1. **Step 1 of 2: prepare.** Pick a successful build (the newest is preselected; production
   only ever promotes an image that already exists, so deploy to staging first). DeployOne
   describes exactly what will run: the image repository, tag and **digest**, the commit, the
   target server, every hostname, the variable and secret names, the release it replaces, and
   the payload's SHA-256. Nothing has run yet.
2. **Step 2 of 2: confirm.** Tick "I reviewed the image digest" and confirm. Only you can do
   this, with the one-time token this tab received in step 1 (A3).

The release then runs like any other, and the deployment page follows it live. If anything the
release covers changes between the two steps (a secret re-set, a domain added, another release
going live), confirming is refused with `release_changed` and you prepare again.

## Approvals

Production releases awaiting confirmation, and recent decisions. The demo leaves one pending,
prepared by Priya: as Priya you can confirm or cancel it; as another admin you can see who
prepared it and cancel it, but not confirm it; deployers and viewers cannot prepare one at all
(A11).

## Settings

- **Team**: members and their roles (viewer, deployer, admin), adding a person with a temporary
  password, changing roles.
- **GitHub**: the organization's GitHub connection (only the token's last four characters are
  shown) and the repository picker's source.
- **Audit log** (admins): every change and release, newest first, filterable, append-only:
  `server.ready`, `deployment.requested`, `deploy.requested`, `deploy.confirmed`,
  `deployment.live`, `deploy.executed`, `domain.certificate_issued`, and so on.

## Admin, System

For instance administrators (`make demo` creates `qa-instance-admin@northwind.example`): each
worker's heartbeat and whether it is alive, whether the build daemon answers, the storage and
key modes, and instance-wide counts. No heartbeat means nothing will build or release, and the
page says so.

## What each role sees

| | Viewer | Deployer | Admin |
| --- | --- | --- | --- |
| Overview, servers, projects, deployments, logs, domains | Yes | Yes | Yes |
| Deploy and roll back development and staging | No | Yes | Yes |
| Edit staging variables and domains | No | Yes | Yes |
| Register servers, connect GitHub, create projects and environments | No | No | Yes |
| Prepare and confirm production releases | No | No | Yes (own only) |
| Members, audit log | No | No | Yes |
