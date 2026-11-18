"use client";

import { CpuIcon, PlusIcon, ServerIcon, WifiIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { RoleNote } from "@/components/role-note";
import { ServerStatusChip } from "@/components/status-chips";
import { Surface } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Skeleton } from "@/components/ui/skeleton";
import { useCurrentOrg } from "@/features/orgs/api";
import { formatRelative } from "@/lib/format";
import { can } from "@/lib/roles";

import { useServers } from "../api";
import { AddServerDialog } from "./add-server-dialog";

export function ServersScreen() {
  const { role } = useCurrentOrg();
  const q = useServers();
  const router = useRouter();
  const [open, setOpen] = React.useState(false);
  const admin = can(role, "admin");
  return (
    <>
      <PageHeader
        title="Servers"
        description="The machines your environments run on. Each runs the DeployOne agent and a proxy that obtains its own certificates."
        actions={
          admin && (
            <Button size="sm" onClick={() => setOpen(true)}>
              <PlusIcon />
              Register a server
            </Button>
          )
        }
      />
      {!admin && <RoleNote className="mb-4">Only admins register and remove servers.</RoleNote>}
      {q.isError ? (
        <Surface>
          <ErrorState error={q.error} onRetry={() => void q.refetch()} />
        </Surface>
      ) : !q.data ? (
        <div className="grid gap-3 md:grid-cols-2">
          {Array.from({ length: 2 }, (_, i) => (
            <Skeleton key={i} className="h-44 rounded-2xl" />
          ))}
        </div>
      ) : q.data.length === 0 ? (
        <Surface>
          <EmptyState
            icon={ServerIcon}
            title="No servers yet"
            description="Register any Linux server you can reach over SSH. DeployOne installs Docker, its agent and a TLS proxy, then deploys your projects there."
            action={admin ? <Button size="sm" onClick={() => setOpen(true)}>Register a server</Button> : undefined}
          />
        </Surface>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {q.data.map((s) => {
            return (
              <Link
                key={s.id}
                href={`/servers/${s.id}`}
                data-qa="server-card"
                className="surface flex flex-col gap-3 p-5 transition-shadow hover:shadow-[var(--elev-3)] focus-visible:outline-2 focus-visible:outline-ring"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 text-[15px] font-semibold">
                      <ServerIcon className="size-4 text-subtle" />
                      {s.name}
                    </div>
                    <div className="mt-0.5 font-mono text-[12px] text-muted-foreground">
                      {s.username}@{s.host}:{s.port}
                    </div>
                  </div>
                  <ServerStatusChip status={s.status} />
                </div>
                <div className="grid grid-cols-3 gap-2 text-[12px]">
                  <Fact label="Docker" value={s.docker_version ?? "n/a"} />
                  <Fact label="Environments" value={String(s.environments)} />
                  <Fact label="Containers" value={s.containers != null ? String(s.containers) : "n/a"} />
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
                  <span className="inline-flex items-center gap-1">
                    <WifiIcon className="size-3.5" />
                    {s.agent.online ? `Agent online, seen ${formatRelative(s.agent.last_seen_at)}` : s.agent.enrolled ? "Agent offline" : "No agent yet"}
                  </span>
                  {s.os_name && (
                    <span className="inline-flex items-center gap-1">
                      <CpuIcon className="size-3.5" />
                      {s.os_name} {s.arch}
                    </span>
                  )}
                  {s.labels.map((l) => (
                    <Chip key={l}>{l}</Chip>
                  ))}
                </div>
              </Link>
            );
          })}
        </div>
      )}
      <AddServerDialog open={open} onOpenChange={setOpen} onCreated={(s) => router.push(`/servers/${s.id}`)} />
    </>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-muted/60 px-2.5 py-1.5">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="tabular truncate font-medium">{value}</div>
    </div>
  );
}
