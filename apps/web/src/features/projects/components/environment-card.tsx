"use client";

import { ExternalLinkIcon, GitBranchIcon, RocketIcon, ServerIcon, ShieldCheckIcon, WebhookIcon } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";

import { Hint } from "@/components/hint";
import { DeploymentStatusChip, EnvironmentKindChip } from "@/components/status-chips";
import { Button } from "@/components/ui/button";
import { ProductionReleaseDialog } from "@/features/approvals/components/release-dialog";
import { useDeploy } from "@/features/deployments/api";
import { errorMessage } from "@/lib/api/errors";
import type { EnvironmentOut } from "@/lib/api/types";
import { formatRelative, shortSha } from "@/lib/format";
import { canChangeEnvironment } from "@/lib/roles";

export function EnvironmentCard({ env, projectId, role, hasRepo }: { env: EnvironmentOut; projectId: string; role: string | undefined; hasRepo: boolean }) {
  const deploy = useDeploy();
  const [releasing, setReleasing] = React.useState(false);
  const allowed = canChangeEnvironment(role, env.kind);
  const production = env.kind === "production";
  return (
    <div className="surface flex min-w-0 flex-col gap-4 p-5" data-qa={`env-${env.name}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[15px] font-semibold">
            {env.name}
            <EnvironmentKindChip kind={env.kind} />
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px] text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <GitBranchIcon className="size-3.5" />
              {env.branch}
            </span>
            <span className="inline-flex items-center gap-1">
              <ServerIcon className="size-3.5" />
              {env.server.name}
            </span>
            {env.auto_deploy && (
              <span className="inline-flex items-center gap-1">
                <WebhookIcon className="size-3.5" />
                deploys on push
                <Hint term="autoDeploy" />
              </span>
            )}
            {production && (
              <span className="inline-flex items-center gap-1 text-warning">
                <ShieldCheckIcon className="size-3.5" />
                confirmed releases only
                <Hint term="confirmation" />
              </span>
            )}
          </div>
        </div>
        {allowed &&
          (production ? (
            <Button size="sm" onClick={() => setReleasing(true)} disabled={!hasRepo} data-qa="release-production">
              <ShieldCheckIcon />
              Release to production
            </Button>
          ) : (
            <Button
              size="sm"
              disabled={!hasRepo || deploy.isPending}
              data-qa={`deploy-${env.name}`}
              onClick={() =>
                deploy.mutate(
                  { environment_id: env.id },
                  {
                    onSuccess: (d) => toast.success(`Deployment #${d.number} queued: building ${env.branch}`, { action: { label: "Watch", onClick: () => window.location.assign(`/deployments/${d.id}`) } }),
                    onError: (e) => toast.error(errorMessage(e)),
                  },
                )
              }
            >
              <RocketIcon />
              {deploy.isPending ? "Queuing..." : `Deploy ${env.branch}`}
            </Button>
          ))}
      </div>
      <div className="rounded-xl bg-muted/60 p-3.5">
        {env.current ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0 text-[13px]">
              <div className="flex items-center gap-2">
                <DeploymentStatusChip status="live" />
                <Link href={`/deployments/${env.current.deployment_id}`} className="font-medium hover:underline">
                  Release #{env.current.number}
                </Link>
                <span className="text-muted-foreground">build #{env.current.build_number}</span>
              </div>
              <div className="mt-1 truncate text-[12.5px] text-muted-foreground">
                <span className="font-mono">{shortSha(env.current.commit_sha)}</span> {env.current.commit_message}, live {formatRelative(env.current.live_at)}
              </div>
            </div>
            {env.last_deployment_status && !["live", "superseded"].includes(env.last_deployment_status) && (
              <div className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
                latest attempt <DeploymentStatusChip status={env.last_deployment_status} />
              </div>
            )}
          </div>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            {hasRepo ? (production ? "Nothing live yet. Production releases a build that already exists: deploy to staging first." : "Nothing live yet. Deploy to build and release the branch.") : "Connect a repository first (Repository tab)."}
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
        {env.urls.length ? (
          env.urls.map((u) => (
            <a key={u} href={u} target="_blank" rel="noreferrer" className="inline-flex max-w-full min-w-0 items-center gap-1 rounded-lg bg-primary-soft px-2 py-1 font-medium break-all text-primary hover:underline">
              {u.replace("https://", "")}
              <ExternalLinkIcon className="size-3" />
            </a>
          ))
        ) : (
          <span className="text-muted-foreground">No hostname: attach a domain in the Domains tab.</span>
        )}
        <span className="ml-auto text-muted-foreground">
          {env.variables} variables, port {env.container_port}, health {env.health_path}
          <Hint term="healthCheck" />
        </span>
      </div>
      {production && <ProductionReleaseDialog env={env} projectId={projectId} open={releasing} onOpenChange={setReleasing} />}
    </div>
  );
}
