"""Prometheus metrics. Each one is incremented at a real call site (named next to it). The
API and the agent gateway serve them on ``/metrics``; the worker on
``WORKER_METRICS_PORT``."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

_LATENCY = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300)
_LONG = (1, 2.5, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800)

# core/middleware.py
HTTP_REQUESTS = Counter(
    "deployone_http_requests_total",
    "HTTP requests by route template",
    ["method", "route", "status"],
)
HTTP_SECONDS = Histogram(
    "deployone_http_request_seconds",
    "HTTP request latency by route template",
    ["route"],
    buckets=_LATENCY,
)
# builds/service.py
BUILDS = Counter("deployone_builds_total", "Builds by trigger and result", ["trigger", "status"])
BUILD_SECONDS = Histogram(
    "deployone_build_seconds", "Clone, build and push duration", ["status"], buckets=_LONG
)
# deployments/release.py
RELEASES = Counter(
    "deployone_releases_total",
    "Releases by environment kind, kind and outcome",
    ["environment_kind", "kind", "outcome"],
)
RELEASE_SECONDS = Histogram(
    "deployone_release_seconds",
    "Time from a built image to a live (or failed) release",
    ["outcome"],
    buckets=_LONG,
)
# confirmations/service.py
CONFIRMATIONS = Counter(
    "deployone_confirmations_total",
    "Production releases through the two-step confirmation",
    ["kind", "stage"],
)
# gateway/router.py
AGENT_REQUESTS = Counter(
    "deployone_agent_requests_total",
    "Agent gateway calls by endpoint and outcome",
    ["endpoint", "outcome"],
)
AGENT_JOBS = Counter(
    "deployone_agent_jobs_total", "Operations sent to server agents", ["op", "outcome"]
)
AGENT_JOB_SECONDS = Histogram(
    "deployone_agent_job_seconds",
    "Time from queueing an agent operation to its result",
    ["op"],
    buckets=_LATENCY,
)
AGENTS_ONLINE = Gauge("deployone_agents_online", "Agents that sent a heartbeat recently")
# logs/streams.py
LOG_LINES = Counter("deployone_log_lines_total", "Log lines streamed", ["kind"])
LOG_REDACTIONS = Counter(
    "deployone_log_redactions_total", "Secret values replaced in streamed log lines", ["kind"]
)
# servers/setup.py
SERVER_SETUPS = Counter(
    "deployone_server_setups_total", "Server registrations over SSH", ["outcome"]
)
# github/webhooks.py
WEBHOOKS = Counter("deployone_webhooks_total", "GitHub webhook deliveries", ["event", "outcome"])
# domains/service.py
CERTIFICATE_CHECKS = Counter(
    "deployone_certificate_checks_total", "Certificate probes of attached domains", ["outcome"]
)
# core/kv.py, dashboard/service.py, github/service.py
CACHE = Counter("deployone_cache_requests_total", "Cache lookups", ["cache", "result"])
DEPENDENCY_ERRORS = Counter(
    "deployone_dependency_errors_total",
    "Failed calls to a dependency",
    ["dependency", "operation"],
)
# audit/service.py
AUDIT_ENTRIES = Counter(
    "deployone_audit_entries_total", "Audit entries written, by action group", ["group"]
)
# worker.py
WORKER_TICKS = Counter("deployone_worker_ticks_total", "Worker loop iterations", ["outcome"])
