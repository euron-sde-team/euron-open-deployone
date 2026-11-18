"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { BuildOut, DeploymentDetail, DeploymentOut, LogPage } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";
import { inMotion } from "@/lib/status";

export interface DeploymentFilters {
  project_id?: string;
  environment_id?: string;
  status?: DeploymentOut["status"];
}

export function useDeployments(filters: DeploymentFilters = {}, limit = 50) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.deployments(orgId, { ...filters, limit }),
    queryFn: async (): Promise<DeploymentOut[]> =>
      (await unwrap(api.GET("/api/v1/deployments", { params: { query: { org_id: orgId, limit, ...filters } } }))).items,
    enabled: !!orgId,
    staleTime: STALE.list,
    refetchInterval: (q) => (q.state.data?.some((d) => inMotion(d.status)) ? 2_000 : 15_000),
  });
}

export function useDeployment(id: string) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.deployment(orgId, id),
    queryFn: (): Promise<DeploymentDetail> => unwrap(api.GET("/api/v1/deployments/{deployment_id}", { params: { path: { deployment_id: id } } })),
    enabled: !!orgId && !!id,
    staleTime: STALE.live,
    refetchInterval: (q) => (q.state.data && inMotion(q.state.data.status) ? 1_500 : 15_000),
  });
}

export function useBuilds(projectId?: string) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.builds(orgId, projectId),
    queryFn: (): Promise<BuildOut[]> =>
      unwrap(api.GET("/api/v1/builds", { params: { query: { org_id: orgId, project_id: projectId, limit: 50 } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
  });
}

export function useLogHistory(id: string, kind: "build" | "release" | "runtime", enabled: boolean) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: [...qk.deployment(orgId, id), "logs", kind],
    queryFn: (): Promise<LogPage> =>
      unwrap(api.GET("/api/v1/deployments/{deployment_id}/logs/history", { params: { path: { deployment_id: id }, query: { kind } } })),
    enabled: !!orgId && !!id && enabled,
  });
}

function useRefreshDeployments() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return () => {
    void client.invalidateQueries({ queryKey: ["o", orgId, "deployments"] });
    void client.invalidateQueries({ queryKey: qk.projects(orgId) });
    void client.invalidateQueries({ queryKey: qk.overview(orgId) });
  };
}

export function useDeploy() {
  const refresh = useRefreshDeployments();
  return useMutation({
    mutationFn: (body: { environment_id: string; ref?: string | null; build_id?: string | null }) => unwrap(api.POST("/api/v1/deployments", { body })),
    onSuccess: refresh,
  });
}

export function useRollback() {
  const refresh = useRefreshDeployments();
  return useMutation({
    mutationFn: (deploymentId: string) =>
      unwrap(api.POST("/api/v1/deployments/{deployment_id}/rollback", { params: { path: { deployment_id: deploymentId } } })),
    onSuccess: refresh,
  });
}
