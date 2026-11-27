"use client";

import { ArrowLeftIcon, KeyRoundIcon, PlugZapIcon, RefreshCwIcon, ServerIcon, TerminalSquareIcon, Trash2Icon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { CodeBlock } from "@/components/code-block";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { CopyButton } from "@/components/copy-button";
import { ErrorState } from "@/components/error-state";
import { MetaList } from "@/components/meta-list";
import { PageHeader } from "@/components/page-header";
import { ServerStatusChip } from "@/components/status-chips";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCurrentOrg } from "@/features/orgs/api";
import { errorMessage } from "@/lib/api/errors";
import type { InstallCommand } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { formatBytes, formatDateTime, formatRelative } from "@/lib/format";
import { can } from "@/lib/roles";
import { inMotion } from "@/lib/status";

import { useServer, useServerAction, useServerHealth, useSetupLog } from "../api";

export function ServerDetailScreen({ id }: { id: string }) {
  const { role } = useCurrentOrg();
  const admin = can(role, "admin");
  const q = useServer(id);
  const s = q.data;
  const running = !!s && inMotion(s.status);
  const log = useSetupLog(id, running);
  // Polling stops the moment setup finishes; fetch once more so the last steps
  // ("Server ready" or the failure) are not lost between the final poll and the status flip.
  const wasRunning = React.useRef(running);
  const refetchLog = log.refetch;
  React.useEffect(() => {
    if (wasRunning.current && !running) void refetchLog();
    wasRunning.current = running;
  }, [running, refetchLog]);
  const [live, setLive] = React.useState(false);
  const health = useServerHealth(id, live);
  const actions = useServerAction(id);
  const router = useRouter();
  const [install, setInstall] = React.useState<InstallCommand | null>(null);
  const [removing, setRemoving] = React.useState(false);

  if (q.isError) {
    return (
      <Surface>
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      </Surface>
    );
  }
  if (!s) return <Skeleton className="h-96 rounded-2xl" />;
  const docker = (health.data?.docker ?? {}) as Record<string, unknown>;

  return (
    <>
      <PageHeader
        eyebrow={
          <Link href="/servers" className="inline-flex items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground">
            <ArrowLeftIcon className="size-3.5" />
            Servers
          </Link>
        }
        title={
          <span className="flex items-center gap-2">
            <ServerIcon className="size-5 text-subtle" />
            {s.name}
            <ServerStatusChip status={s.status} />
          </span>
        }
        description={s.status_detail}
        actions={
          admin && (
            <>
              <Button size="sm" onClick={() => actions.setup.mutate(undefined, { onError: (e) => toast.error(errorMessage(e)) })} disabled={running || actions.setup.isPending}>
                <PlugZapIcon />
                {s.status === "ready" ? "Run setup again" : "Verify and install"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRemoving(true)} aria-label="Remove server">
                <Trash2Icon />
              </Button>
            </>
          )
        }
      />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_1.25fr]">
        <div className="flex flex-col gap-4">
          <Surface>
            <SurfaceHeader title="Connection" description="How DeployOne reached this server when it set it up." />
            <div className="px-5 pb-5">
              <MetaList className="sm:grid-cols-2 lg:grid-cols-2"
                items={[
                  { label: "Address", value: <span className="font-mono">{s.username}@{s.host}:{s.port}</span> },
                  { label: "Host key", value: <span className="font-mono text-[12px] break-all">{s.host_key_fingerprint ?? "Recorded on first connection"}</span> },
                  { label: "System", value: s.os_name ? `${s.os_name} (${s.arch})` : "n/a" },
                  { label: "Docker", value: s.docker_version ?? "n/a" },
                  { label: "Agent", value: s.agent.enrolled ? `${s.agent.version ?? ""} on ${s.agent.hostname ?? ""}, ${s.agent.online ? "online" : "offline"}` : "Not installed yet" },
                  { label: "Base domain", value: s.base_domain ?? "None" },
                  { label: "Last setup", value: s.setup_finished_at ? formatDateTime(s.setup_finished_at) : "Never" },
                ]}
              />
            </div>
          </Surface>
          {s.status !== "ready" && (
            <Surface>
              <SurfaceHeader
                title={<span className="flex items-center gap-1.5"><KeyRoundIcon className="size-4" />Step 1: authorize DeployOne&apos;s key</span>}
                description={s.key_source === "generated" ? "Run this once on the server, as the user above. Then verify." : "You provided this key's private half."}
              />
              <div className="px-5 pb-5">
                <CodeBlock value={s.authorize_command} label="Authorize the key" />
              </div>
            </Surface>
          )}
          <Surface>
            <SurfaceHeader
              title={<span className="flex items-center gap-1.5"><TerminalSquareIcon className="size-4" />Or install with one command</span>}
              description="No SSH from DeployOne: run this as root on the server. It installs Docker if needed and the agent, which enrolls by itself."
              action={
                admin && (
                  <Button size="sm" variant="outline" onClick={() => actions.installCommand.mutate(undefined, { onSuccess: setInstall, onError: (e) => toast.error(errorMessage(e)) })}>
                    Create command
                  </Button>
                )
              }
            />
            {install && (
              <div className="px-5 pb-5">
                <div className="flex items-start gap-2">
                  <CodeBlock value={install.command} label="Install command" className="flex-1" />
                  <CopyButton value={install.command} label="Copy install command" />
                </div>
                <p className="mt-2 text-[12px] text-muted-foreground">One use only, valid until {formatDateTime(install.expires_at)}.</p>
              </div>
            )}
          </Surface>
          <Surface>
            <SurfaceHeader
              title="Health"
              description={health.data?.checked_live ? "Asked the agent just now" : `From the last heartbeat, ${formatRelative(s.last_seen_at)}`}
              action={
                <Button size="sm" variant="ghost" onClick={() => (live ? void health.refetch() : setLive(true))} disabled={!s.agent.online || health.isFetching}>
                  <RefreshCwIcon className={cn(health.isFetching && "animate-spin")} />
                  Check now
                </Button>
              }
            />
            <div className="grid grid-cols-2 gap-2 px-5 pb-5 text-[12.5px]">
              {[
                ["Running containers", docker.containers_running ?? docker.containers],
                ["Managed by DeployOne", docker.managed_running ?? s.containers],
                ["CPUs", docker.cpus],
                ["Memory", typeof docker.memory_bytes === "number" ? formatBytes(docker.memory_bytes) : undefined],
                ["Images", docker.images],
                ["Storage driver", docker.storage_driver],
              ].map(([label, value]) => (
                <div key={String(label)} className="rounded-lg bg-muted/60 px-3 py-2">
                  <div className="text-[11px] text-muted-foreground">{String(label)}</div>
                  <div className="tabular font-medium">{value != null ? String(value) : "n/a"}</div>
                </div>
              ))}
            </div>
          </Surface>
        </div>
        <Surface>
          <SurfaceHeader title="Setup log" description={running ? "Live: DeployOne is working on this server now." : "The last registration, step by step."} />
          <div className="px-5 pb-5">
            <div className="h-[560px] overflow-auto rounded-xl bg-code-bg p-3 font-mono text-[12px] leading-[1.55] text-code-fg" role="log" aria-label="Setup log" data-qa="setup-log">
              {log.data?.lines.length ? (
                log.data.lines.map((l, i) => (
                  <div key={`${l.id}-${i}`} className={cn("break-all whitespace-pre-wrap", l.stream === "system" && "font-semibold text-[var(--log-system)]", l.stream === "stderr" && "text-[var(--log-stderr)]")}>
                    {l.text}
                  </div>
                ))
              ) : (
                <div className="py-10 text-center text-code-muted">
                  {s.status === "pending" ? "Authorize the key, then press Verify and install. Each step appears here as it runs." : "No setup log yet."}
                </div>
              )}
            </div>
          </div>
        </Surface>
      </div>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Remove ${s.name}?`}
        description="DeployOne forgets the server and its key. The agent stops being trusted. Environments must be moved or deleted first."
        confirmLabel="Remove server"
        pending={actions.remove.isPending}
        onConfirm={() =>
          actions.remove.mutate(undefined, {
            onSuccess: () => router.push("/servers"),
            onError: (e) => {
              setRemoving(false);
              toast.error(errorMessage(e));
            },
          })
        }
      />
      <Link href="/servers" className={cn(buttonVariants({ variant: "ghost", size: "sm" }), "sr-only")}>
        Back
      </Link>
    </>
  );
}
