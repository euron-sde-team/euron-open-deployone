"use client";

import { useQuery } from "@tanstack/react-query";

import { ErrorState } from "@/components/error-state";
import { MetaList } from "@/components/meta-list";
import { PageHeader } from "@/components/page-header";
import { RoleNote } from "@/components/role-note";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Chip } from "@/components/ui/chip";
import { Skeleton } from "@/components/ui/skeleton";
import { usePermissions } from "@/features/auth/api";
import { api, unwrap } from "@/lib/api/client";
import { formatRelative } from "@/lib/format";

export function SystemScreen() {
  const { instanceAdmin } = usePermissions();
  const q = useQuery({ queryKey: ["system"], queryFn: () => unwrap(api.GET("/api/v1/system")), enabled: instanceAdmin, refetchInterval: 10_000 });
  if (!instanceAdmin) return <RoleNote>The system view is for instance administrators.</RoleNote>;
  return (
    <>
      <PageHeader title="System" description="This DeployOne installation: its backends, the build daemon and the workers." />
      {q.isError ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      ) : !q.data ? (
        <Skeleton className="h-64 rounded-2xl" />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Surface>
            <SurfaceHeader title="Installation" />
            <div className="px-5 pb-5">
              <MetaList
                className="sm:grid-cols-2 lg:grid-cols-2"
                items={[
                  { label: "Version", value: q.data.version },
                  { label: "Environment", value: q.data.environment },
                  { label: "Object storage", value: q.data.storage },
                  { label: "Sealing keys", value: q.data.key_mode },
                  { label: "Build daemon", value: <Chip tone={q.data.builder_reachable ? "success" : "danger"}>{q.data.builder_reachable ? "Reachable over mutual TLS" : "Unreachable"}</Chip> },
                  ...Object.entries(q.data.counts).map(([k, v]) => ({ label: k, value: String(v) })),
                ]}
              />
            </div>
          </Surface>
          <Surface>
            <SurfaceHeader title="Workers" />
            <div className="divide-y divide-hairline px-5 pb-3">
              {q.data.workers.map((w) => (
                <div key={w.name} className="flex items-center gap-3 py-2.5 text-[13px]">
                  <Chip tone={w.alive ? "success" : "neutral"}>{w.alive ? "Alive" : "Stopped"}</Chip>
                  <span className="font-mono text-[12px]">{w.name}</span>
                  <span className="ml-auto text-[12px] text-muted-foreground">seen {formatRelative(w.last_seen_at)}</span>
                </div>
              ))}
            </div>
          </Surface>
        </div>
      )}
    </>
  );
}
