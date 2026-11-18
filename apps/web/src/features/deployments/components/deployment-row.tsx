"use client";

import { GitCommitHorizontalIcon, RotateCcwIcon, WebhookIcon } from "lucide-react";
import Link from "next/link";

import { DeploymentStatusChip, EnvironmentKindChip } from "@/components/status-chips";
import type { DeploymentOut } from "@/lib/api/types";
import { formatDuration, formatRelative, shortSha } from "@/lib/format";

/** One deployment as a dense, clickable row (lists, overview, project history). */
export function DeploymentRow({ d, showProject = true }: { d: DeploymentOut; showProject?: boolean }) {
  return (
    <Link
      href={`/deployments/${d.id}`}
      data-qa="deployment-row"
      className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-xl px-4 py-3 transition-colors hover:bg-accent/50 focus-visible:outline-2 focus-visible:outline-ring"
    >
      <div className="flex min-w-[9.5rem] items-center gap-2">
        <DeploymentStatusChip status={d.status} />
        {d.is_current && <span className="text-[11px] font-semibold text-savings">current</span>}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5 text-[13px] font-medium">
          {showProject && <span>{d.project_name}</span>}
          {showProject && <span className="text-faint">/</span>}
          <span>{d.environment_name}</span>
          <EnvironmentKindChip kind={d.environment_kind} />
          <span className="tabular text-muted-foreground">#{d.number}</span>
          {d.kind === "rollback" && (
            <span className="inline-flex items-center gap-1 text-[12px] text-warning">
              <RotateCcwIcon className="size-3.5" />
              rollback
            </span>
          )}
        </div>
        <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[12.5px] text-muted-foreground">
          <GitCommitHorizontalIcon className="size-3.5 shrink-0" />
          <span className="font-mono text-[12px]">{shortSha(d.build.commit_sha)}</span>
          <span className="truncate">{d.build.commit_message || "No commit message"}</span>
        </div>
      </div>
      <div className="flex items-center gap-3 text-[12px] text-muted-foreground">
        {d.trigger === "webhook" && (
          <span className="inline-flex items-center gap-1" title="Started by a push">
            <WebhookIcon className="size-3.5" />
            push
          </span>
        )}
        <span className="tabular">{d.duration_s != null ? formatDuration(d.duration_s * 1000) : ""}</span>
        <span className="w-20 text-right">{formatRelative(d.created_at)}</span>
      </div>
    </Link>
  );
}
