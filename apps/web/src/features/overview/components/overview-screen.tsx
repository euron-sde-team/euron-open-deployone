"use client";

import { CheckCircle2Icon, FolderGit2Icon, GaugeIcon, GlobeLockIcon, RocketIcon, ServerIcon, ShieldCheckIcon, TimerIcon } from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Stat } from "@/components/stat";
import { Surface, SurfaceHeader } from "@/components/surface";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DeploymentRow } from "@/features/deployments/components/deployment-row";
import { useCurrentOrg } from "@/features/orgs/api";
import { formatDuration, formatPercent, plural } from "@/lib/format";

import { useOverview } from "../api";

export function OverviewScreen() {
  const { org } = useCurrentOrg();
  const q = useOverview();
  const c = q.data?.counts;
  return (
    <>
      <PageHeader
        title="Overview"
        description={org ? `What ${org.name} is running, and how its releases went this week.` : undefined}
        actions={
          <Link href="/projects" className={buttonVariants({ size: "sm" })}>
            <RocketIcon />
            Deploy something
          </Link>
        }
      />
      {q.isError ? (
        <Surface>
          <ErrorState error={q.error} onRetry={() => void q.refetch()} />
        </Surface>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Servers ready" icon={ServerIcon} loading={!c} value={c ? `${c.servers_ready} of ${c.servers}` : ""} detail="Agents reporting in" />
            <Stat label="Live environments" icon={CheckCircle2Icon} loading={!c} value={c ? `${c.live_environments} of ${c.environments}` : ""} detail={c ? `across ${c.projects} projects` : ""} />
            <Stat
              label="Release success, 7 days"
              icon={GaugeIcon}
              loading={!c}
              value={c ? formatPercent(c.success_rate_7d) : ""}
              tone={c && (c.success_rate_7d ?? 100) < 80 ? "warn" : "good"}
              detail={c ? `${c.succeeded_7d} live, ${c.failed_7d} failed, ${plural(c.rollbacks_7d, "rollback")}` : ""}
            />
            <Stat
              label="Awaiting confirmation"
              icon={ShieldCheckIcon}
              loading={!c}
              value={c ? c.pending_confirmations : ""}
              tone={c && c.pending_confirmations > 0 ? "warn" : "default"}
              detail={<Link href="/approvals" className="text-primary hover:underline">Production approvals</Link>}
            />
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-[1.4fr_1fr]">
            <Surface>
              <SurfaceHeader title="Releases, last 14 days" description="Each bar is the day's deployments that went live or failed." />
              <div className="h-56 px-3 pb-4">
                {!q.data ? (
                  <Skeleton className="h-full w-full" />
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={q.data.series.map((p) => ({ ...p, day: p.date.slice(5) }))} margin={{ left: -18, right: 8, top: 8 }}>
                      <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                      <XAxis dataKey="day" tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--chart-axis)" }} />
                      <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--chart-axis)" }} />
                      <Tooltip cursor={{ fill: "var(--accent)" }} contentStyle={{ background: "var(--popover)", border: "none", borderRadius: 10, boxShadow: "var(--elev-3)", fontSize: 12 }} />
                      <Bar dataKey="succeeded" name="Live" stackId="a" fill="var(--series-1)" isAnimationActive={false} />
                      <Bar dataKey="failed" name="Failed" stackId="a" fill="var(--danger)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </Surface>
            <Surface>
              <SurfaceHeader title="This week" />
              <div className="grid grid-cols-2 gap-3 px-5 pb-5">
                <MiniStat icon={RocketIcon} label="Deployments" value={c?.deployments_7d} />
                <MiniStat icon={TimerIcon} label="Median release" value={c?.median_release_s != null ? formatDuration(c.median_release_s * 1000) : "n/a"} />
                <MiniStat icon={GlobeLockIcon} label="Domains with TLS" value={c ? `${c.domains_active} of ${c.domains}` : undefined} />
                <MiniStat icon={FolderGit2Icon} label="Projects" value={c?.projects} />
              </div>
            </Surface>
          </div>
          <Surface className="mt-4">
            <SurfaceHeader
              title="Recent deployments"
              action={
                <Link href="/deployments" className={buttonVariants({ size: "sm", variant: "ghost" })}>
                  View all
                </Link>
              }
            />
            <div className="px-1 pb-2">
              {!q.data ? (
                <div className="space-y-2 px-4 pb-3">
                  {Array.from({ length: 4 }, (_, i) => (
                    <Skeleton key={i} className="h-12 w-full" />
                  ))}
                </div>
              ) : q.data.recent.length === 0 ? (
                <EmptyState
                  icon={RocketIcon}
                  title="No deployments yet"
                  description="Register a server, create a project from a GitHub repository, and deploy it: every release shows up here."
                  action={
                    <Link href="/servers" className={buttonVariants({ size: "sm" })}>
                      Register a server
                    </Link>
                  }
                />
              ) : (
                q.data.recent.map((d) => <DeploymentRow key={d.id} d={d} />)
              )}
            </div>
          </Surface>
        </>
      )}
    </>
  );
}

function MiniStat({ icon: Icon, label, value }: { icon: typeof RocketIcon; label: string; value: React.ReactNode }) {
  return (
    <div className="rounded-xl bg-muted/60 p-3">
      <div className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
        <Icon className="size-3.5" />
        {label}
      </div>
      <div className="tabular mt-1 text-[18px] font-semibold">{value ?? <Skeleton className="h-6 w-12" />}</div>
    </div>
  );
}
