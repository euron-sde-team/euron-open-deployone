"use client";

import { ArrowLeftIcon, CheckCircle2Icon, CircleDashedIcon, ExternalLinkIcon, Loader2Icon, RotateCcwIcon, ShieldCheckIcon, XCircleIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ErrorState } from "@/components/error-state";
import { MetaList } from "@/components/meta-list";
import { PageHeader } from "@/components/page-header";
import { BuildStatusChip, DeploymentStatusChip, EnvironmentKindChip } from "@/components/status-chips";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ProductionReleaseDialog } from "@/features/approvals/components/release-dialog";
import { useCurrentOrg } from "@/features/orgs/api";
import { useProject } from "@/features/projects/api";
import { errorMessage } from "@/lib/api/errors";
import { cn } from "@/lib/cn";
import { formatDateTime, formatDuration, shortSha } from "@/lib/format";
import { canChangeEnvironment } from "@/lib/roles";
import { inMotion } from "@/lib/status";

import { useDeployment, useRollback } from "../api";
import { LogViewer, type LogKind } from "./log-viewer";

const STEP_LABEL: Record<string, string> = {
  "image.pull": "Pull the image by digest",
  "container.run": "Start the new container",
  "container.health": "Health check",
  "proxy.route": "Route the proxy",
  "proxy.probe": "Answer through the proxy",
  "container.stop": "Stop the replaced release",
  "container.remove": "Remove a container",
};

export function DeploymentDetailScreen({ id }: { id: string }) {
  const { role } = useCurrentOrg();
  const q = useDeployment(id);
  const d = q.data;
  const project = useProject(d?.project_id ?? "");
  const rollback = useRollback();
  const router = useRouter();
  const [tab, setTab] = React.useState<LogKind>("release");
  const [confirming, setConfirming] = React.useState(false);
  const [prodRollback, setProdRollback] = React.useState(false);

  React.useEffect(() => {
    if (d && d.status === "building") setTab("build");
  }, [d?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  if (q.isError) {
    return (
      <Surface>
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      </Surface>
    );
  }
  if (!d) return <Skeleton className="h-96 rounded-2xl" />;
  const env = project.data?.environments.find((e) => e.id === d.environment_id);
  const allowed = canChangeEnvironment(role, d.environment_kind);
  const production = d.environment_kind === "production";

  return (
    <>
      <PageHeader
        eyebrow={
          <Link href="/deployments" className="inline-flex items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground">
            <ArrowLeftIcon className="size-3.5" />
            Deployments
          </Link>
        }
        title={
          <span className="flex flex-wrap items-center gap-2">
            {d.project_name} / {d.environment_name} #{d.number}
            <DeploymentStatusChip status={d.status} />
            <EnvironmentKindChip kind={d.environment_kind} />
          </span>
        }
        description={d.error ?? `${d.kind === "rollback" ? "Rollback" : "Release"} of build #${d.build.number} (${shortSha(d.build.commit_sha)}) ${d.build.commit_message}`}
        actions={
          allowed &&
          d.can_rollback_to && (
            <Button size="sm" variant="outline" onClick={() => (production ? setProdRollback(true) : setConfirming(true))} data-qa="rollback">
              {production ? <ShieldCheckIcon /> : <RotateCcwIcon />}
              Roll back to this release
            </Button>
          )
        }
      />
      <div className="grid gap-4 xl:grid-cols-[1fr_22rem]">
        <Surface>
          <Tabs value={tab} onValueChange={(v) => setTab(v as LogKind)}>
            <div className="px-5 pt-4">
              <TabsList>
                <TabsTrigger value="build">Build log</TabsTrigger>
                <TabsTrigger value="release">Release log</TabsTrigger>
                <TabsTrigger value="runtime">Runtime log</TabsTrigger>
              </TabsList>
            </div>
            {(["build", "release", "runtime"] as const).map((k) => (
              <TabsContent key={k} value={k} className="p-5 pt-3">
                {tab === k && (
                  <LogViewer
                    deploymentId={d.id}
                    kind={k}
                    emptyText={
                      k === "runtime"
                        ? d.status === "live" || d.status === "superseded" || d.status === "rolled_back"
                          ? "No output from the container yet."
                          : "Runtime logs appear once the container starts."
                        : k === "build"
                          ? "The build has not started yet."
                          : "The release starts once the image is built."
                    }
                  />
                )}
              </TabsContent>
            ))}
          </Tabs>
        </Surface>
        <div className="flex flex-col gap-4">
          <Surface>
            <SurfaceHeader title="Release" />
            <div className="px-5 pb-5">
              <MetaList
                className="sm:grid-cols-2 lg:grid-cols-2 xl:grid-cols-2"
                items={[
                  { label: "Server", value: d.server_name },
                  { label: "Trigger", value: d.trigger === "confirmation" ? "Confirmed by its author" : d.trigger === "webhook" ? "Push to GitHub" : d.triggered_by_label },
                  { label: "Started", value: formatDateTime(d.created_at) },
                  { label: "Took", value: d.duration_s != null ? formatDuration(d.duration_s * 1000) : inMotion(d.status) ? "Running" : "n/a" },
                  { label: "Container", value: <span className="font-mono text-[12px] break-all">{d.container_name ?? "n/a"}</span> },
                  { label: "Build", value: <BuildStatusChip status={d.build.status} /> },
                ]}
              />
              <div className="mt-3 rounded-xl bg-muted/60 p-3 font-mono text-[11.5px] break-all text-muted-foreground">
                {d.build.image_ref ?? "Image not built yet"}
                {d.build.image_digest && <div className="mt-1">{d.build.image_digest}</div>}
              </div>
              {d.urls.length > 0 && d.status === "live" && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {d.urls.map((u) => (
                    <a key={u} href={u} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-lg bg-primary-soft px-2 py-1 text-[12.5px] font-medium text-primary hover:underline">
                      {u.replace("https://", "")}
                      <ExternalLinkIcon className="size-3" />
                    </a>
                  ))}
                </div>
              )}
            </div>
          </Surface>
          <Surface>
            <SurfaceHeader title="Steps on the server" description="Each is one signed operation the agent ran." />
            <ol className="flex flex-col gap-1 px-5 pb-5">
              {d.steps.length === 0 && <li className="text-[13px] text-muted-foreground">{d.build.status === "failed" ? "The build failed, so nothing reached the server." : "None yet."}</li>}
              {d.steps.map((s, i) => {
                const Icon = s.status === "succeeded" ? CheckCircle2Icon : s.status === "failed" || s.status === "expired" ? XCircleIcon : s.status === "queued" || s.status === "delivered" ? Loader2Icon : CircleDashedIcon;
                return (
                  <li key={i} className="flex items-start gap-2.5 rounded-lg px-2 py-1.5 text-[13px]">
                    <Icon className={cn("mt-0.5 size-4 shrink-0", s.status === "succeeded" ? "text-savings" : s.status === "failed" || s.status === "expired" ? "text-danger" : "animate-spin text-primary")} />
                    <div className="min-w-0">
                      <div>{STEP_LABEL[s.op] ?? s.op}</div>
                      {s.error && <div className="text-[12px] text-danger">{s.error}</div>}
                    </div>
                  </li>
                );
              })}
            </ol>
          </Surface>
        </div>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        destructive={false}
        title={`Roll ${d.environment_name} back to #${d.number}?`}
        description="Its image starts again, the proxy is pointed at it once it is healthy, and the current release is stopped."
        confirmLabel="Roll back"
        pending={rollback.isPending}
        onConfirm={() =>
          rollback.mutate(d.id, {
            onSuccess: (r) => {
              setConfirming(false);
              toast.success(`Rollback #${r.number} started`);
              router.push(`/deployments/${r.id}`);
            },
            onError: (e) => {
              setConfirming(false);
              toast.error(errorMessage(e));
            },
          })
        }
      />
      {production && env && <ProductionReleaseDialog env={env} projectId={d.project_id} open={prodRollback} onOpenChange={setProdRollback} rollbackOf={{ id: d.id, number: d.number }} />}
    </>
  );
}
