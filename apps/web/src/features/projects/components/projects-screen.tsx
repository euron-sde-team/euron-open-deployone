"use client";

import { FolderGit2Icon, GitBranchIcon, PlusIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { DeploymentStatusChip, EnvironmentKindChip } from "@/components/status-chips";
import { Surface } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { useCurrentOrg } from "@/features/orgs/api";
import { errorMessage } from "@/lib/api/errors";
import { formatRelative, shortSha } from "@/lib/format";
import { can } from "@/lib/roles";

import { useCreateProject, useProjects } from "../api";

export function ProjectsScreen() {
  const { role } = useCurrentOrg();
  const q = useProjects();
  const [open, setOpen] = React.useState(false);
  const admin = can(role, "admin");
  return (
    <>
      <PageHeader
        title="Projects"
        description="One application each, built from one GitHub repository and released to its environments."
        actions={
          admin && (
            <Button size="sm" onClick={() => setOpen(true)}>
              <PlusIcon />
              New project
            </Button>
          )
        }
      />
      {q.isError ? (
        <Surface>
          <ErrorState error={q.error} onRetry={() => void q.refetch()} />
        </Surface>
      ) : !q.data ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {Array.from({ length: 2 }, (_, i) => (
            <Skeleton key={i} className="h-48 rounded-2xl" />
          ))}
        </div>
      ) : q.data.length === 0 ? (
        <Surface>
          <EmptyState
            icon={FolderGit2Icon}
            title="No projects yet"
            description="A project is one app from one GitHub repository. Create one, connect its repository, and add a staging and a production environment."
            action={admin ? <Button size="sm" onClick={() => setOpen(true)}>New project</Button> : undefined}
          />
        </Surface>
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {q.data.map((p) => (
            <Link key={p.id} href={`/projects/${p.id}`} data-qa="project-card" className="surface flex flex-col gap-4 p-5 transition-shadow hover:shadow-[var(--elev-3)] focus-visible:outline-2 focus-visible:outline-ring">
              <div>
                <div className="text-[15px] font-semibold">{p.name}</div>
                <div className="mt-0.5 flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
                  <GitBranchIcon className="size-3.5" />
                  {p.repository ? p.repository.full_name : "No repository connected"}
                </div>
              </div>
              <div className="flex flex-col gap-2">
                {p.environments.length === 0 && <p className="text-[12.5px] text-muted-foreground">No environments yet.</p>}
                {p.environments.map((e) => (
                  <div key={e.id} className="flex items-center gap-2 rounded-xl bg-muted/60 px-3 py-2 text-[12.5px]">
                    <span className="w-24 truncate font-medium">{e.name}</span>
                    <EnvironmentKindChip kind={e.kind} />
                    <span className="flex-1 truncate text-muted-foreground">
                      {e.current ? (
                        <>
                          build #{e.current.build_number} <span className="font-mono">{shortSha(e.current.commit_sha)}</span>, live {formatRelative(e.current.live_at)}
                        </>
                      ) : (
                        "Nothing live yet"
                      )}
                    </span>
                    {e.last_deployment_status && e.last_deployment_status !== "live" && e.last_deployment_status !== "superseded" && (
                      <DeploymentStatusChip status={e.last_deployment_status} />
                    )}
                  </div>
                ))}
              </div>
            </Link>
          ))}
        </div>
      )}
      <NewProjectDialog open={open} onOpenChange={setOpen} />
    </>
  );
}

function NewProjectDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateProject();
  const router = useRouter();
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate({ name, description }, { onSuccess: (p) => router.push(`/projects/${p.id}`) });
          }}
        >
          <DialogHeader>
            <DialogTitle>New project</DialogTitle>
            <DialogDescription>Next you connect its GitHub repository and add environments.</DialogDescription>
          </DialogHeader>
          <DialogBody className="grid gap-4">
            <Field label="Name" htmlFor="prj-name">
              <Input id="prj-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Storefront" required />
            </Field>
            <Field label="Description" htmlFor="prj-desc" hint="Optional">
              <Input id="prj-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
            </Field>
            {create.isError && <p className="text-[13px] text-danger">{errorMessage(create.error)}</p>}
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              Create project
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
