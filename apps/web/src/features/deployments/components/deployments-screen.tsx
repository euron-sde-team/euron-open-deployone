"use client";

import { RocketIcon } from "lucide-react";
import * as React from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Surface } from "@/components/surface";
import { SimpleSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useProjects } from "@/features/projects/api";
import type { DeploymentStatus } from "@/lib/api/types";
import { DEPLOYMENT } from "@/lib/status";

import { useDeployments } from "../api";
import { DeploymentRow } from "./deployment-row";

export function DeploymentsScreen() {
  const [projectId, setProjectId] = React.useState("");
  const [status, setStatus] = React.useState("");
  const projects = useProjects();
  const q = useDeployments({ project_id: projectId || undefined, status: (status || undefined) as DeploymentStatus | undefined }, 100);
  return (
    <>
      <PageHeader
        title="Deployments"
        description="Every release, newest first: what was built, where it went, and whether it went live."
        actions={
          <div className="flex flex-wrap gap-2">
            <SimpleSelect
              value={projectId}
              onValueChange={setProjectId}
              aria-label="Project"
              size="sm"
              className="w-40"
              options={[{ value: "", label: "All projects" }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]}
            />
            <SimpleSelect
              value={status}
              onValueChange={setStatus}
              aria-label="Status"
              size="sm"
              className="w-36"
              options={[{ value: "", label: "Any status" }, ...Object.entries(DEPLOYMENT).map(([value, l]) => ({ value, label: l.label }))]}
            />
          </div>
        }
      />
      <Surface>
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => void q.refetch()} />
        ) : !q.data ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : q.data.length === 0 ? (
          <EmptyState
            icon={RocketIcon}
            title={projectId || status ? "No deployments match" : "No deployments yet"}
            description={projectId || status ? "Clear the filters to see every deployment." : "Deploy an environment from its project page; each release appears here with its logs."}
          />
        ) : (
          <div className="p-1">{q.data.map((d) => <DeploymentRow key={d.id} d={d} />)}</div>
        )}
      </Surface>
    </>
  );
}
