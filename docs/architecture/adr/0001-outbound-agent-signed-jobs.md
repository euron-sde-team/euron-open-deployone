# 0001: An outbound-only agent that runs signed jobs from a fixed allowlist

**Status:** accepted

**Context.** After a server is registered, the control plane has to start containers,
rewrite proxy routes and read logs on it for the rest of its life. The obvious options are
to keep using SSH for everything, or to run a small daemon on the server that the control
plane calls. Keeping SSH means the control plane holds a root-capable shell on every server
forever, and every operation is a shell string assembled at run time. An inbound daemon
means an open port on every server, a TLS identity per server, and firewall rules teams get
wrong. Either way, whoever gets into the control plane's network or database can run
anything on every server. Acceptance criterion A9 rules that out: no general-purpose remote
command execution anywhere.

**Decision.** SSH is used once, at registration, to install Docker and the agent
(`servers/setup.py`); after that the control plane only talks to the server through a Go
agent (`apps/agent`) that never listens on a port. It long-polls a separate gateway app
(`deployone gateway`, its own port, none of the dashboard routes) over HTTPS with a per-server
credential issued at a one-time enrollment. Every operation it receives is an Ed25519-signed
envelope over the exact payload bytes, verified against the installation public key it
pinned at enrollment, addressed to its own server id, unexpired and not seen before. The
operation must be one of 11 fixed names, the same list in Python (`agents/models.py`, also a
database CHECK) and Go (`internal/ops`), checked by a unit test, and its parameters must
match a strict model on both sides. There is no shell operation and no way to add one from
the control plane.

**Consequences.** Servers need no inbound port beyond 80 and 443 for the apps themselves, and
can sit behind NAT. A party that can write `agent_jobs` rows, or sit in the middle of the
agent's connection, still cannot make the agent run anything without the sealed signing key.
Adding a capability (say, `container.exec` for a debug shell) is a deliberate change to both
allowlists, the parameter models and the database CHECK, reviewed as such, not a string the
control plane can send. The cost is latency (an operation waits for the next long-poll,
usually milliseconds because the gateway is woken through Redis) and a second app to run and
scale. The signing key is not rotated in 0.1.0; rotating it means re-enrolling agents.
