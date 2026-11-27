"use client";

import { GithubIcon, ScrollTextIcon, Trash2Icon, UserPlusIcon } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { RoleNote } from "@/components/role-note";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/ui/label";
import { SimpleSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useMe } from "@/features/auth/api";
import { useAddMember, useCurrentOrg, useMembers, useRemoveMember, useUpdateMember } from "@/features/orgs/api";
import { errorMessage } from "@/lib/api/errors";
import type { MemberRole } from "@/lib/api/types";
import { formatDateTime, formatRelative, initials } from "@/lib/format";
import { can, MEMBER_ROLES, ROLE_DESCRIPTION, ROLE_LABEL } from "@/lib/roles";

import { useAudit, useGitHubActions, useGitHubConnection } from "../api";

export function SettingsScreen() {
  const { org, role } = useCurrentOrg();
  const admin = can(role, "admin");
  const [tab, setTab] = React.useState("team");
  return (
    <>
      <PageHeader title="Settings" description={org ? `${org.name}: people and roles, the GitHub connection, and the audit log.` : undefined} />
      <Tabs value={tab} onValueChange={(v) => setTab(String(v))}>
        <TabsList>
          <TabsTrigger value="team">Team</TabsTrigger>
          <TabsTrigger value="github">GitHub</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
        </TabsList>
        <TabsContent value="team" className="mt-4">
          <TeamPanel admin={admin} />
        </TabsContent>
        <TabsContent value="github" className="mt-4">
          <GitHubPanel admin={admin} />
        </TabsContent>
        <TabsContent value="audit" className="mt-4">
          {admin ? <AuditPanel /> : <RoleNote>The audit log is for admins.</RoleNote>}
        </TabsContent>
      </Tabs>
    </>
  );
}

function TeamPanel({ admin }: { admin: boolean }) {
  const { orgId } = useCurrentOrg();
  const me = useMe();
  const q = useMembers(orgId);
  const add = useAddMember(orgId);
  const update = useUpdateMember(orgId);
  const remove = useRemoveMember(orgId);
  const [email, setEmail] = React.useState("");
  const [name, setName] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [newRole, setNewRole] = React.useState<MemberRole>("deployer");
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.4fr_1fr]">
      <Surface>
        <SurfaceHeader title="People" description="Roles apply to the whole organization." />
        <div className="divide-y divide-hairline px-5 pb-3">
          {!q.data ? (
            <Skeleton className="mb-3 h-20" />
          ) : (
            q.data.map((m) => (
              <div key={m.user_id} className="flex flex-wrap items-center gap-3 py-3 text-[13px]" data-qa="member-row">
                <span className="flex size-8 items-center justify-center rounded-full bg-primary-soft text-[12px] font-semibold text-primary">{initials(m.name)}</span>
                <div className="min-w-0 flex-1">
                  <div className="font-medium">
                    {m.name} {m.user_id === me.data?.id && <span className="text-muted-foreground">(you)</span>}
                  </div>
                  <div className="text-[12px] text-muted-foreground">
                    {m.email}, {m.last_login_at ? `signed in ${formatRelative(m.last_login_at)}` : "never signed in"}
                  </div>
                </div>
                {admin ? (
                  <SimpleSelect
                    value={m.role}
                    size="sm"
                    className="w-32"
                    aria-label={`Role of ${m.name}`}
                    onValueChange={(v) => update.mutate({ userId: m.user_id, role: v as MemberRole }, { onError: (e) => toast.error(errorMessage(e)) })}
                    options={MEMBER_ROLES.map((r) => ({ value: r, label: ROLE_LABEL[r] }))}
                  />
                ) : (
                  <Chip>{ROLE_LABEL[m.role]}</Chip>
                )}
                {admin && m.user_id !== me.data?.id && (
                  <Button size="icon-xs" variant="ghost" aria-label={`Remove ${m.name}`} onClick={() => remove.mutate(m.user_id, { onError: (e) => toast.error(errorMessage(e)) })}>
                    <Trash2Icon />
                  </Button>
                )}
              </div>
            ))
          )}
        </div>
      </Surface>
      <div className="flex flex-col gap-4">
        <Surface>
          <SurfaceHeader title="Roles" />
          <dl className="grid gap-3 px-5 pb-5 text-[13px]">
            {MEMBER_ROLES.map((r) => (
              <div key={r}>
                <dt className="font-medium">{ROLE_LABEL[r]}</dt>
                <dd className="text-muted-foreground">{ROLE_DESCRIPTION[r]}</dd>
              </div>
            ))}
          </dl>
        </Surface>
        {admin && (
          <Surface>
            <SurfaceHeader title="Add a person" description="A new account needs a name and a temporary password." />
            <form
              className="grid gap-3 px-5 pb-5"
              onSubmit={(e) => {
                e.preventDefault();
                add.mutate(
                  { email, role: newRole, name: name || null, password: password || null },
                  { onSuccess: () => { toast.success(`${email} added`); setEmail(""); setName(""); setPassword(""); }, onError: (err) => toast.error(errorMessage(err)) },
                );
              }}
            >
              <Field label="Email" htmlFor="m-email">
                <Input id="m-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </Field>
              <Field label="Name" htmlFor="m-name" hint="Only for a new account">
                <Input id="m-name" value={name} onChange={(e) => setName(e.target.value)} />
              </Field>
              <Field label="Temporary password" htmlFor="m-pass" hint="10+ characters, upper and lower case, a digit">
                <Input id="m-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
              </Field>
              <Field label="Role">
                <SimpleSelect value={newRole} onValueChange={(v) => setNewRole(v as MemberRole)} aria-label="Role" options={MEMBER_ROLES.map((r) => ({ value: r, label: ROLE_LABEL[r] }))} />
              </Field>
              <Button type="submit" size="sm" disabled={add.isPending}>
                <UserPlusIcon />
                Add person
              </Button>
            </form>
          </Surface>
        )}
      </div>
    </div>
  );
}

function GitHubPanel({ admin }: { admin: boolean }) {
  const q = useGitHubConnection();
  const { connect, disconnect } = useGitHubActions();
  const [token, setToken] = React.useState("");
  if (q.isError) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const c = q.data;
  return (
    <Surface>
      <SurfaceHeader
        title={<span className="inline-flex items-center gap-2"><GithubIcon className="size-4" />GitHub</span>}
        description="A token with read access to your repositories and permission to create webhooks. Sealed at rest; only its last four characters are ever shown."
      />
      <div className="px-5 pb-5 text-[13px]">
        {!c ? (
          <Skeleton className="h-16" />
        ) : c.connected ? (
          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-muted/60 p-3">
            <span>
              Connected as <b>{c.login}</b> with a token ending in <span className="font-mono">{c.token_hint}</span>, since {formatDateTime(c.connected_at)}.
            </span>
            <span className="text-muted-foreground">API: {c.api_url}</span>
            {admin && (
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => disconnect.mutate()}>
                Disconnect
              </Button>
            )}
          </div>
        ) : admin ? (
          <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); connect.mutate(token, { onSuccess: () => setToken(""), onError: (err) => toast.error(errorMessage(err)) }); }}>
            <Input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="GitHub token" aria-label="GitHub token" className="max-w-sm" required />
            <Button type="submit" size="sm" disabled={connect.isPending}>
              Connect GitHub
            </Button>
          </form>
        ) : (
          <RoleNote>Not connected. An admin connects GitHub.</RoleNote>
        )}
      </div>
    </Surface>
  );
}

const ACTION_FILTERS = [
  { value: "", label: "Everything" },
  { value: "deploy.", label: "Production confirmations" },
  { value: "deployment.", label: "Deployments" },
  { value: "build.", label: "Builds" },
  { value: "server.", label: "Servers" },
  { value: "domain.", label: "Domains" },
  { value: "variable.", label: "Variables" },
  { value: "org.", label: "Team" },
  { value: "auth.", label: "Sign-ins" },
];

function AuditPanel() {
  const [action, setAction] = React.useState("");
  const q = useAudit(action, true);
  return (
    <Surface>
      <SurfaceHeader
        title="Audit log"
        description="Append-only: the database itself refuses to change or delete an entry."
        action={<SimpleSelect value={action} onValueChange={setAction} aria-label="Filter" size="sm" className="w-52" options={ACTION_FILTERS} />}
      />
      <div className="divide-y divide-hairline px-5 pb-3">
        {q.isError ? (
          <ErrorState error={q.error} compact />
        ) : !q.data ? (
          <Skeleton className="mb-3 h-40" />
        ) : q.data.length === 0 ? (
          <EmptyState compact icon={ScrollTextIcon} title="No entries" description="Changes and releases are recorded here as they happen." />
        ) : (
          q.data.map((e) => (
            <div key={e.id} className="grid gap-1 py-2.5 text-[13px] sm:grid-cols-[9rem_14rem_1fr]" data-qa="audit-row">
              <span className="tabular text-[12px] text-muted-foreground">{formatDateTime(e.at)}</span>
              <span className="font-mono text-[12px] font-medium">{e.action}</span>
              <span className="min-w-0 truncate text-muted-foreground">
                {e.actor_email ?? e.actor_role}
                {Object.keys(e.details).length > 0 && <span className="text-faint"> {summarize(e.details)}</span>}
              </span>
            </div>
          ))
        )}
      </div>
    </Surface>
  );
}

function summarize(details: Record<string, unknown>): string {
  return Object.entries(details)
    .filter(([, v]) => v != null && typeof v !== "object")
    .slice(0, 4)
    .map(([k, v]) => `${k}=${String(v).slice(0, 40)}`)
    .join(" ");
}

