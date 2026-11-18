# 0007: The server agent is a Go binary with no dependencies beyond the standard library

**Status:** accepted

**Context.** Every other component in the Euron Open program is Python (FastAPI) or
TypeScript (Next.js). The agent is different: it runs unattended as root on servers
DeployOne does not own, on whatever Linux distribution the team uses, and is installed by
copying one file over SFTP or by a one-line `curl ... | sh`. A Python agent would need an
interpreter and a virtual environment on every server, and its dependency tree would be
part of the attack surface on every host.

**Decision.** The agent is written in Go 1.24 using only the standard library
(`apps/agent/go.mod` has no `require` block): a minimal Docker Engine API client over the
unix socket (`internal/docker`), the gateway client, Ed25519 verification, the operations,
the Traefik manager, probes and the log shipper. It is compiled statically
(`CGO_ENABLED=0`) for linux/amd64 and linux/arm64 inside the control plane image build, so
the binary a server receives comes from the same commit as the control plane that signs
its jobs. It is linted with gofmt, go vet and golangci-lint (with gosec) and tested with
`go test`.

**Consequences.** Installing the agent is copying one file and one JSON config; there is
nothing to resolve or upgrade on the server, and no third-party module can be compromised
upstream. The cost is a second language in the repository, a hand-written Docker client
that covers only what the 11 operations need, and a duplicated allowlist and parameter rules
(Python and Go), kept in sync by `tests/unit/agents/test_ops.py`. Agent self-update is not in
0.1.0: re-running setup or the install command replaces the binary.
