# Architecture decisions

| # | Decision |
| --- | --- |
| [0001](0001-outbound-agent-signed-jobs.md) | An outbound-only agent that runs signed jobs from a fixed allowlist |
| [0002](0002-two-step-confirmation-bound-to-digest.md) | Production releases need a two-step confirmation bound to a payload digest |
| [0003](0003-isolated-build-daemon-mutual-tls.md) | Builds run on an isolated Docker Engine reached over mutual TLS |
| [0004](0004-postgres-claims-redis-wake-lists.md) | Postgres row claims plus Redis wake lists, not Celery or a broker |
| [0005](0005-traefik-file-provider-acme.md) | Traefik with the file provider and its own ACME client on every server |
| [0006](0006-redis-streams-live-logs.md) | Live logs on Redis Streams, with an object-storage archive |
| [0007](0007-go-agent-standard-library-only.md) | The server agent is a Go binary with no dependencies beyond the standard library |
