# Threat model

Scope: DeployOne's control plane (API, agent gateway, worker, web), the build daemon, the
server agent, and the infrastructure `infra/terraform` provisions with its default settings.
Not in scope: a compromised control plane host or AWS account, a compromised registered
server (root on a server owns that server's containers and the agent's credential),
GitHub itself, leaked deployment secrets, or denial of service against a deployment you
operate yourself.

## Assets

- The registered servers: the ability to run a container on them is the ability to run code
  as root-equivalent (Docker) on a team's machines.
- Production releases: what runs in a production environment, and who decided it.
- Sealed secrets: environment secrets, SSH private keys, GitHub tokens, webhook secrets, the
  installation's agent signing key.
- Source code reachable with the GitHub token.
- The audit log, as the record of who released what.
- Session tokens, agent secrets, enrollment tokens, confirmation tokens.

## Actors and capabilities

| Actor | Can do |
| --- | --- |
| Viewer | Read the organization's servers, projects, builds, deployments, logs, domains and variable names |
| Deployer | Also build, deploy and roll back development and staging, edit their variables and domains |
| Admin | Everything in the organization, including registering servers and preparing and confirming their own production releases |
| Instance administrator | Admin in every organization, plus `GET /api/v1/system`; no confirmation bypass |
| GitHub (webhook sender) | Trigger builds and non-production releases of repositories whose secret it holds |
| A server agent | Receive operations for its own server, report their results, ship logs for its own deployments |
| An attacker with no account | Only the public routes: sign-in (rate-limited, locking), the webhook (signature required), agent enrollment (one-time token required) and the install script and binary (no secret inside without a valid token) |
| An attacker with an account in another organization | Sees 404 for every id outside their organizations |

## Threats and mitigations

| Threat | Mitigation |
| --- | --- |
| A production release without a deliberate human decision (a push, a misclick, a script, a compromised deployer) | Production is refused on every direct path (409), production cannot auto-deploy (database CHECK plus API plus webhook code), only admins prepare, and only the preparer confirms, with a one-time token and the digest, inside the TTL (A3) |
| What is confirmed is not what runs (a substituted build, a secret changed, another release went live, the environment moved servers, a domain added) | The digest covers image digest, commit, environment, server, port, health path, hostnames, the replaced release and a configuration version; `begin` re-describes the release from current state and refuses on any difference (`release_changed`); the worker re-checks the binding to deployment, environment and build |
| Someone who learns a confirmation id (URL, log, screenshot) releases it | The token is returned once and only its hash is stored; the author check means even a second admin with the token cannot confirm. The dashboard keeps the token in `sessionStorage` for that tab only |
| A double submit releases twice | `begin` locks the row and requires `pending`; one deployment is created |
| A malicious or compromised control plane database writes an operation for an agent | The agent runs only envelopes signed by the installation key, whose private half is sealed (KMS or the local master key); unsigned or wrongly signed rows are refused |
| A man in the middle of the agent's connection injects an operation | Same: signature over the exact payload, pinned public key, target server id, expiry and replay set; and the gateway URL is `https://` in production |
| An operation outside "deploy a container" (a shell, a host mount, a privileged container) | 11 fixed operations with strict parameter models on both sides; containers named `d1-*`, labelled managed, never privileged, `no-new-privileges`, loopback ports, images only from configured registries. The proxy is the one container the agent creates with host networking, and it has no Docker socket |
| An agent credential used against another server | The secret resolves to exactly one server; operations, results and log shipping are filtered by that server |
| A Dockerfile attacks the control plane (reads its secrets, its network, its Docker) | Builds run on a separate Docker Engine reached with mutual TLS; no control plane container has a Docker socket; on AWS the build host is in a private subnet with HTTPS egress only. The only control plane secrets a build sees are the clone token (through `GIT_ASKPASS`) and registry push credentials |
| A build leaks a production secret into an image | Secrets cannot be build arguments (database CHECK); only plain `build_time` variables are |
| A secret printed by an application shows up in logs | Literal redaction of the environment's secret values on every stored and streamed line, plus patterns for DeployOne and GitHub credential shapes (A8) |
| A forged webhook triggers builds | HMAC-SHA256 of the raw body under a per-repository sealed secret, constant-time compare; deliveries deduplicated; per-IP rate limit |
| Cross-tenant reads or writes | Structural scoping in the repository layer, 404 for foreign ids, `CrossTenantWriteError` on a mis-stamped write (A10) |
| A server registered against instance metadata, to steal the control plane's cloud credentials over SSH | `check_host` refuses link-local and metadata addresses and names at the API boundary, in every numeric IPv4 spelling and IPv4-mapped IPv6 |
| A rebuilt or impersonated server receives the SSH key and setup | Host key pinned on first use; a changed key is refused before authenticating |
| History rewritten to hide a release | `audit_logs` is append-only by trigger; the confirmed entry commits with the deployment row |
| Credential stuffing on sign-in | Argon2, per-IP rate limit, per-account lockout in Postgres (works without Redis) |
| CSRF against the dashboard | HttpOnly cookie plus the required `X-D1-CSRF` header, CORS allowlist, never `*` in production |
| A misconfigured production deployment (demo secrets, plaintext builder, insecure registry, ACME test CA) | The production boot guard refuses to start and lists every problem |

## Explicit 0.1.0 limitations (documented, not silently dropped)

- **Domain changes on a live production environment are admin-only but not confirmed.**
  Attaching or detaching a domain on a production environment requires the admin role and is
  audited, and it reroutes the live release immediately through the route lock; it does not
  go through the two-step confirmation. The image and configuration that run are unchanged.
  A pending production confirmation prepared before the change is invalidated by it
  (`release_changed`), because hostnames are part of the digest.
- **Production variable edits take effect only on the next confirmed release.** They are
  admin-only and audited, and a changed configuration version invalidates any pending
  confirmation, but the edit itself is not confirmed.
- **Server hosts are judged twice.** `check_host` judges the literal value at the API
  boundary; at every SSH connection `core/net.py` `vet_host` resolves the name again,
  refuses metadata and link-local addresses (and private or loopback ones with
  `SERVER_ALLOW_PRIVATE=false`), and the session connects to the approved address, so a
  name re-pointed after registration cannot redirect setup to instance metadata.
- **Redaction is literal.** Transformed secrets (encoded, split, reversed) are not caught.
- **Trust on first use for SSH host keys.** The very first connection accepts whatever key
  the server presents and records it; verify the fingerprint shown on the server page.
- **The agent's replay set is in memory.** It survives for 24 hours inside one agent process;
  after an agent restart, replay is still bounded by each envelope's expiry
  (`AGENT_JOB_TTL_S`, or the operation's own timeout plus 30 seconds).
- **No signing key rotation.** The installation's Ed25519 key is created once; rotating it
  means re-enrolling every agent (register the servers again).
- **`audit_logs` TRUNCATE.** The trigger is row-level (`UPDATE`, `DELETE`); a database owner
  can still `TRUNCATE` or drop the trigger. Restrict the database role DeployOne runs as if
  that matters to you.
- **No SSH key passphrases**, and no SSO, in 0.1.0 (Roadmap).
