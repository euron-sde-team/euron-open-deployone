# 0004: Postgres row claims plus Redis wake lists, not Celery or a broker

**Status:** accepted

**Context.** DeployOne has four kinds of background work: releases, builds, server setups,
and operations for agents. All of them already have a row with a status that the dashboard
shows and that other code reasons about (is something releasing in this environment, is
this confirmation executing). A broker (Celery on Redis, SQS) would hold a second copy of
"what is pending" that can disagree with the row: a message lost after the row was written,
a message redelivered after the row moved on, a task acknowledged by a worker that died.
The release path also needs a hard rule that a broker cannot express on its own: at most one
release in flight per environment, across every worker.

**Decision.** Postgres is the queue. Work is a row in a status, claimed atomically:
deployments with `FOR UPDATE SKIP LOCKED` plus a savepoint `UPDATE ... WHERE status =
'queued'` under the partial unique index `uq_deployments_one_active_per_environment`; builds
with a guarded `UPDATE`; setups and agent operations with `SKIP LOCKED`. Redis only carries
wake-ups (`core/queue.py`): bounded lists (`LPUSH`, `LTRIM 0 15`, `EXPIRE`) that a waiter
`BLPOP`s, so new work starts at once instead of on the next poll. Every waiter also times out
and reads Postgres again (`WORKER_POLL_INTERVAL_S`, the gateway every 5 seconds). A worker
that dies leaves rows in an active status that housekeeping fails after a bounded time.

**Consequences.** One source of truth: what the dashboard shows is what the worker will do.
A lost or duplicated wake-up costs at most one poll interval, never a job or a double run.
Workers scale horizontally with no coordination beyond the database, and the one-release-per-
environment rule is a constraint, not a convention. The costs: polling load on Postgres is
proportional to the number of idle workers and agents (small: indexed partial-index lookups),
and there is no built-in retry with backoff; a failed release stays failed and a person or a
new push starts the next one, which is the behaviour wanted for deploys. Redis is required
(it also carries live logs), but nothing in it is the only copy of durable state.
