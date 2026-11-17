from __future__ import annotations

from deployone.core.schemas import ApiModel
from deployone.deployments.schemas import DeploymentOut


class OverviewCounts(ApiModel):
    servers: int
    servers_ready: int
    projects: int
    environments: int
    live_environments: int
    deployments_7d: int
    succeeded_7d: int
    failed_7d: int
    rollbacks_7d: int
    success_rate_7d: float | None
    median_release_s: float | None
    pending_confirmations: int
    domains: int
    domains_active: int


class DayPoint(ApiModel):
    date: str
    succeeded: int
    failed: int


class OverviewOut(ApiModel):
    counts: OverviewCounts
    series: list[DayPoint]
    recent: list[DeploymentOut]
