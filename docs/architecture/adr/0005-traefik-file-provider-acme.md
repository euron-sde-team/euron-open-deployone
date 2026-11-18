# 0005: Traefik with the file provider and its own ACME client on every server

**Status:** accepted

**Context.** Every server needs a reverse proxy that terminates TLS for the apps on it,
obtains and renews certificates from Let's Encrypt (A4), and can be re-pointed from one
container to another atomically for releases and rollbacks (A6, A7). The usual Traefik setup
uses its Docker provider: Traefik reads the Docker socket and routes by container labels.
That hands the proxy, a process facing the internet, root-equivalent access to the server's
Docker, and lets any container that sets the right labels claim a hostname. Caddy was the
other candidate in [docs/PLAN.md](../../PLAN.md).

**Decision.** The agent runs Traefik (`PROXY_IMAGE`, default `traefik:v3.3.6`) as the `d1-proxy` container in the host network, with the **file provider** watching a
directory only the agent writes, and an ACME certificate resolver using the HTTP-01 challenge
against `ACME_DIRECTORY_URL` (`apps/agent/internal/proxy`). Traefik gets no Docker socket. A
route is one YAML file per environment (`env-<id>.yml`) mapping every hostname to one
loopback port, written atomically (temp file and rename) by `proxy.route`; any other route
file claiming one of the same hostnames is removed, so a hostname never has two routers. The
control plane serializes route writes per environment with a Postgres advisory lock and
always writes from the release that is live at that moment. Certificate state is observed,
not managed: the worker asks the agent to `tls.probe` each hostname and records issuer,
serial and expiry; a new serial is a renewal Traefik did on its own.

**Consequences.** The proxy cannot start containers or read their environment, and an app
cannot route itself onto another app's hostname. A release flips traffic by rewriting one
file Traefik reloads, after the new container passed its health check, and a failed probe
puts the previous file back. Traefik owns issuance and renewal (`acme.json` on the server),
so DeployOne has no ACME client of its own to get wrong; the trade-off is that DeployOne
learns about a certificate only by probing it (every `DOMAIN_CHECK_INTERVAL_S`). HTTP-01 means
port 80 must reach the server and DNS must point at it before a certificate can be issued;
DNS-01 and wildcard certificates are Roadmap. Locally the same code path runs against Pebble,
Let's Encrypt's ACME test server, with only the directory URL and a CA bundle changed.
