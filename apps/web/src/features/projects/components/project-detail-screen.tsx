"use client";

import { ArrowLeftIcon, BoxIcon, FolderGit2Icon, GitBranchIcon, GlobeIcon, LayersIcon, PlusIcon, Trash2Icon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { RoleNote } from "@/components/role-note";
import { BuildStatusChip, DomainStatusChip, EnvironmentKindChip } from "@/components/status-chips";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/ui/label";
import { SimpleSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useBuilds, useDeployments } from "@/features/deployments/api";
import { DeploymentRow } from "@/features/deployments/components/deployment-row";
import { useDomainActions, useDomains } from "@/features/domains/api";
import { useCurrentOrg } from "@/features/orgs/api";
import { useServers } from "@/features/servers/api";
import { errorMessage } from "@/lib/api/errors";
import type { EnvironmentKind, ProjectOut } from "@/lib/api/types";
import { formatDate, formatDuration, formatRelative, shortSha } from "@/lib/format";
import { can, canChangeEnvironment } from "@/lib/roles";

import { useConnectRepository, useCreateEnvironment, useDeleteProject, useGitHubRepos, useProject } from "../api";
import { EnvironmentCard } from "./environment-card";
import { VariablesPanel } from "./variables-panel";

export function ProjectDetailScreen({ id }: { id: string }) {
  const { role } = useCurrentOrg();
  const q = useProject(id);
  const [tab, setTab] = React.useState("environments");
  const [addEnv, setAddEnv] = React.useState(false);
  const [deleting, setDeleting] = React.useState(false);
  const del = useDeleteProject();
  const router = useRouter();
  const admin = can(role, "admin");
  if (q.isError) {
    return (
      <Surface>
        <ErrorState error={q.error} onRetry={() => void q.refetch()} />
      </Surface>
    );
  }
  const p = q.data;
  if (!p) return <Skeleton className="h-96 rounded-2xl" />;
  return (
    <>
      <PageHeader
        eyebrow={
          <Link href="/projects" className="inline-flex items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground">
            <ArrowLeftIcon className="size-3.5" />
            Projects
          </Link>
        }
        title={p.name}
        description={
          <span className="inline-flex items-center gap-1.5">
            <GitBranchIcon className="size-3.5" />
            {p.repository ? (
              <a href={p.repository.html_url} target="_blank" rel="noreferrer" className="hover:underline">
                {p.repository.full_name}
              </a>
            ) : (
              "No repository connected"
            )}
            {p.description && <span className="ml-2 text-faint">{p.description}</span>}
          </span>
        }
        actions={
          admin && (
            <>
              <Button size="sm" variant="outline" onClick={() => setAddEnv(true)}>
                <PlusIcon />
                Add environment
              </Button>
              <Button size="sm" variant="ghost" aria-label="Delete project" onClick={() => setDeleting(true)}>
                <Trash2Icon />
              </Button>
            </>
          )
        }
      />
      <Tabs value={tab} onValueChange={(v) => setTab(String(v))}>
        <TabsList>
          <TabsTrigger value="environments">Environments</TabsTrigger>
          <TabsTrigger value="variables">Variables</TabsTrigger>
          <TabsTrigger value="domains">Domains</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
          <TabsTrigger value="repository">Repository</TabsTrigger>
        </TabsList>
        <TabsContent value="environments" className="mt-4">
          {p.environments.length === 0 ? (
            <Surface>
              <EmptyState
                icon={LayersIcon}
                title="No environments yet"
                description="An environment is where a branch runs: a server, a hostname, its own variables. Start with staging, then add production."
                action={admin ? <Button size="sm" onClick={() => setAddEnv(true)}>Add environment</Button> : undefined}
              />
            </Surface>
          ) : (
            <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
              {p.environments.map((e) => (
                <EnvironmentCard key={e.id} env={e} projectId={p.id} role={role} hasRepo={!!p.repository} />
              ))}
            </div>
          )}
        </TabsContent>
        <TabsContent value="variables" className="mt-4 grid gap-4">
          {p.environments.length === 0 ? <RoleNote>Add an environment first: variables belong to one environment.</RoleNote> : p.environments.map((e) => <VariablesPanel key={e.id} env={e} projectId={p.id} role={role} />)}
        </TabsContent>
        <TabsContent value="domains" className="mt-4">
          <DomainsPanel project={p} role={role} />
        </TabsContent>
        <TabsContent value="history" className="mt-4 grid gap-4">
          <HistoryPanel projectId={p.id} />
        </TabsContent>
        <TabsContent value="repository" className="mt-4">
          <RepositoryPanel project={p} admin={admin} />
        </TabsContent>
      </Tabs>
      {admin && <AddEnvironmentDialog projectId={p.id} open={addEnv} onOpenChange={setAddEnv} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${p.name}?`}
        description="Its environments are removed and their containers and routes are taken down on their servers. The audit log keeps its history."
        confirmLabel="Delete project"
        pending={del.isPending}
        onConfirm={() => del.mutate(p.id, { onSuccess: () => router.push("/projects"), onError: (e) => toast.error(errorMessage(e)) })}
      />
    </>
  );
}

function DomainsPanel({ project, role }: { project: ProjectOut; role: string | undefined }) {
  const q = useDomains();
  const { attach, detach } = useDomainActions();
  const editable = project.environments.filter((e) => canChangeEnvironment(role, e.kind));
  const [envId, setEnvId] = React.useState("");
  const [host, setHost] = React.useState("");
  const domains = (q.data ?? []).filter((d) => d.project_id === project.id);
  const generated = project.environments.filter((e) => e.hostname);
  return (
    <Surface>
      <SurfaceHeader title="Domains and certificates" description="Point a domain's DNS A record at the environment's server. The proxy obtains a certificate over ACME (Let's Encrypt) and renews it by itself." />
      <div className="flex flex-col gap-2 px-5 pb-5">
        {generated.map((e) => (
          <div key={e.id} className="flex flex-wrap items-center gap-3 rounded-xl bg-muted/60 px-3 py-2.5 text-[13px]">
            <GlobeIcon className="size-4 text-subtle" />
            <span className="font-medium">{e.hostname}</span>
            <span className="text-muted-foreground">generated for {e.name}</span>
          </div>
        ))}
        {domains.map((d) => (
          <div key={d.id} className="flex flex-wrap items-center gap-3 rounded-xl bg-muted/60 px-3 py-2.5 text-[13px]" data-qa="domain-row">
            <GlobeIcon className="size-4 text-subtle" />
            <span className="font-medium">{d.hostname}</span>
            <span className="text-muted-foreground">{d.environment_name}</span>
            <DomainStatusChip status={d.status} />
            <span className="min-w-0 flex-1 truncate text-[12px] text-muted-foreground">
              {d.status === "active"
                ? `${d.cert_issuer?.replace(/^CN=/, "")}, expires ${formatDate(d.cert_not_after)}${d.cert_renewals ? `, renewed ${d.cert_renewals} times` : ""}`
                : d.status_detail}
            </span>
            {editable.some((e) => e.id === d.environment_id) && (
              <Button size="icon-xs" variant="ghost" aria-label={`Detach ${d.hostname}`} onClick={() => detach.mutate(d.id, { onError: (e) => toast.error(errorMessage(e)) })}>
                <Trash2Icon />
              </Button>
            )}
          </div>
        ))}
        {!domains.length && !generated.length && <EmptyState compact icon={GlobeIcon} title="No domains yet" description="Attach a domain to give an environment a public HTTPS address." />}
        {editable.length > 0 && (
          <form
            className="mt-2 flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              attach.mutate(
                { environment_id: envId || (editable[0]?.id ?? ""), hostname: host },
                { onSuccess: () => { setHost(""); toast.success("Domain attached. Its certificate is issued once it is routed."); }, onError: (err) => toast.error(errorMessage(err)) },
              );
            }}
          >
            <SimpleSelect value={envId || (editable[0]?.id ?? "")} onValueChange={setEnvId} aria-label="Environment" className="w-40" options={editable.map((e) => ({ value: e.id, label: e.name }))} />
            <Input value={host} onChange={(e) => setHost(e.target.value)} placeholder="shop.example.com" aria-label="Hostname" className="max-w-xs" required />
            <Button type="submit" size="sm" disabled={attach.isPending}>
              Attach domain
            </Button>
          </form>
        )}
      </div>
    </Surface>
  );
}

function HistoryPanel({ projectId }: { projectId: string }) {
  const deps = useDeployments({ project_id: projectId }, 30);
  const builds = useBuilds(projectId);
  return (
    <>
      <Surface>
        <SurfaceHeader title="Deployments" />
        <div className="px-1 pb-2">
          {!deps.data ? <Skeleton className="mx-4 mb-4 h-24" /> : deps.data.length === 0 ? <EmptyState compact icon={BoxIcon} title="No deployments yet" description="Deploy an environment to see its history here." /> : deps.data.map((d) => <DeploymentRow key={d.id} d={d} showProject={false} />)}
        </div>
      </Surface>
      <Surface>
        <SurfaceHeader title="Builds" description="Each build is an immutable image in the registry, releasable to any environment." />
        <div className="divide-y divide-hairline px-5 pb-3">
          {(builds.data ?? []).map((b) => (
            <div key={b.id} className="flex flex-wrap items-center gap-3 py-2.5 text-[13px]">
              <span className="tabular w-10 font-medium">#{b.number}</span>
              <BuildStatusChip status={b.status} />
              <span className="font-mono text-[12px]">{shortSha(b.commit_sha)}</span>
              <span className="min-w-0 flex-1 truncate text-muted-foreground">{b.error ?? b.commit_message}</span>
              <span className="font-mono text-[11.5px] text-muted-foreground">{b.image_digest ? shortSha(b.image_digest) : ""}</span>
              <span className="tabular w-16 text-right text-[12px] text-muted-foreground">{b.duration_s != null ? formatDuration(b.duration_s * 1000) : ""}</span>
              <span className="w-16 text-right text-[12px] text-muted-foreground">{formatRelative(b.created_at)}</span>
            </div>
          ))}
        </div>
      </Surface>
    </>
  );
}

function RepositoryPanel({ project, admin }: { project: ProjectOut; admin: boolean }) {
  const repos = useGitHubRepos(admin && !project.repository);
  const connect = useConnectRepository(project.id);
  const [fullName, setFullName] = React.useState("");
  const [dockerfile, setDockerfile] = React.useState("Dockerfile");
  const [context, setContext] = React.useState(".");
  const r = project.repository;
  if (r) {
    return (
      <Surface>
        <SurfaceHeader title={r.full_name} description={`Built from ${r.dockerfile_path} in ${r.build_context}. Default branch ${r.default_branch}.`} />
        <div className="grid gap-2 px-5 pb-5 text-[13px]">
          <div className="rounded-xl bg-muted/60 px-3 py-2.5">
            {r.webhook_active ? "Push webhook active: pushes to tracked branches deploy environments with auto-deploy on." : `No webhook: ${r.webhook_error ?? "pushes do not deploy automatically."}`}
          </div>
          <div className="rounded-xl bg-muted/60 px-3 py-2.5">{r.private ? "Private repository, cloned with your organization's GitHub token (never written to logs)." : "Public repository."}</div>
        </div>
      </Surface>
    );
  }
  if (!admin) return <RoleNote>No repository connected. An admin connects one.</RoleNote>;
  return (
    <Surface>
      <SurfaceHeader title="Connect a GitHub repository" description="DeployOne builds it with docker build from its Dockerfile, and creates a signed push webhook." />
      <form
        className="grid gap-4 px-5 pb-5 sm:grid-cols-3"
        onSubmit={(e) => {
          e.preventDefault();
          connect.mutate({ full_name: fullName, dockerfile_path: dockerfile, build_context: context }, { onError: (err) => toast.error(errorMessage(err)) });
        }}
      >
        <Field label="Repository" className="sm:col-span-3" error={repos.isError ? `${errorMessage(repos.error)}` : undefined}>
          <SimpleSelect
            value={fullName}
            onValueChange={setFullName}
            aria-label="Repository"
            placeholder={repos.isPending ? "Loading repositories..." : "Choose a repository"}
            options={(repos.data ?? []).map((g) => ({ value: g.full_name, label: `${g.full_name}${g.private ? " (private)" : ""}` }))}
          />
        </Field>
        <Field label="Dockerfile" htmlFor="repo-df">
          <Input id="repo-df" value={dockerfile} onChange={(e) => setDockerfile(e.target.value)} />
        </Field>
        <Field label="Build context" htmlFor="repo-ctx">
          <Input id="repo-ctx" value={context} onChange={(e) => setContext(e.target.value)} />
        </Field>
        <div className="flex items-end">
          <Button type="submit" disabled={!fullName || connect.isPending}>
            <FolderGit2Icon />
            Connect repository
          </Button>
        </div>
      </form>
    </Surface>
  );
}

function AddEnvironmentDialog({ projectId, open, onOpenChange }: { projectId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateEnvironment(projectId);
  const servers = useServers();
  const [name, setName] = React.useState("staging");
  const [kind, setKind] = React.useState<EnvironmentKind>("staging");
  const [branch, setBranch] = React.useState("main");
  const [serverId, setServerId] = React.useState("");
  const [port, setPort] = React.useState("8080");
  const [health, setHealth] = React.useState("/");
  const [auto, setAuto] = React.useState(true);
  const sid = serverId || (servers.data?.[0]?.id ?? "");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate(
              { name, kind, branch, server_id: sid, container_port: Number(port) || 8080, health_path: health || "/", auto_deploy: kind !== "production" && auto },
              { onSuccess: () => { onOpenChange(false); toast.success(`${name} added`); } },
            );
          }}
        >
          <DialogHeader>
            <DialogTitle>Add an environment</DialogTitle>
            <DialogDescription>A branch, running on one server, with its own variables and hostname.</DialogDescription>
          </DialogHeader>
          <DialogBody className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="env-name" hint="Lower case, e.g. staging">
              <Input id="env-name" value={name} onChange={(e) => setName(e.target.value)} required />
            </Field>
            <Field label="Kind">
              <SimpleSelect
                value={kind}
                onValueChange={(v) => setKind(v as EnvironmentKind)}
                aria-label="Kind"
                options={[
                  { value: "development", label: "Development" },
                  { value: "staging", label: "Staging" },
                  { value: "production", label: "Production (confirmed releases)" },
                ]}
              />
            </Field>
            <Field label="Branch" htmlFor="env-branch">
              <Input id="env-branch" value={branch} onChange={(e) => setBranch(e.target.value)} />
            </Field>
            <Field label="Server">
              <SimpleSelect value={sid} onValueChange={setServerId} aria-label="Server" options={(servers.data ?? []).map((s) => ({ value: s.id, label: s.name }))} placeholder="Register a server first" />
            </Field>
            <Field label="Container port" htmlFor="env-port">
              <Input id="env-port" inputMode="numeric" value={port} onChange={(e) => setPort(e.target.value)} />
            </Field>
            <Field label="Health check path" htmlFor="env-health">
              <Input id="env-health" value={health} onChange={(e) => setHealth(e.target.value)} />
            </Field>
            <label className="flex items-center gap-2 text-[13px] sm:col-span-2">
              <Switch checked={kind !== "production" && auto} onCheckedChange={setAuto} disabled={kind === "production"} aria-label="Deploy on push" />
              Deploy on every push to {branch}
              {kind === "production" && <span className="text-muted-foreground">(never for production)</span>}
            </label>
            {kind === "production" && <EnvironmentKindChip kind="production" className="w-fit" />}
            {create.isError && <p className="text-[13px] text-danger sm:col-span-2">{errorMessage(create.error)}</p>}
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending || !sid}>
              Add environment
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
