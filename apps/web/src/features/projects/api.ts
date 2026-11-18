"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { EnvironmentKind, GitHubRepoOut, ProjectOut, VariableOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";

export function useProjects() {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.projects(orgId),
    queryFn: (): Promise<ProjectOut[]> => unwrap(api.GET("/api/v1/projects", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
    refetchInterval: 15_000,
  });
}

export function useProject(id: string) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.project(orgId, id),
    queryFn: (): Promise<ProjectOut> => unwrap(api.GET("/api/v1/projects/{project_id}", { params: { path: { project_id: id } } })),
    enabled: !!orgId && !!id,
    staleTime: STALE.detail,
    refetchInterval: 10_000,
  });
}

export function useCreateProject() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return useMutation({
    mutationFn: (body: { name: string; description: string }) => unwrap(api.POST("/api/v1/projects", { body: { ...body, org_id: orgId } })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.projects(orgId) }),
  });
}

function useInvalidateProject(projectId: string) {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return () => {
    void client.invalidateQueries({ queryKey: qk.project(orgId, projectId) });
    void client.invalidateQueries({ queryKey: qk.projects(orgId) });
  };
}

export function useConnectRepository(projectId: string) {
  const refresh = useInvalidateProject(projectId);
  return useMutation({
    mutationFn: (body: { full_name: string; dockerfile_path: string; build_context: string }) =>
      unwrap(api.POST("/api/v1/projects/{project_id}/repository", { params: { path: { project_id: projectId } }, body })),
    onSuccess: refresh,
  });
}

export interface EnvironmentInput {
  name: string;
  kind: EnvironmentKind;
  branch: string;
  server_id: string;
  container_port: number;
  health_path: string;
  auto_deploy: boolean;
}

export function useCreateEnvironment(projectId: string) {
  const refresh = useInvalidateProject(projectId);
  return useMutation({
    mutationFn: (body: EnvironmentInput) =>
      unwrap(api.POST("/api/v1/projects/{project_id}/environments", { params: { path: { project_id: projectId } }, body })),
    onSuccess: refresh,
  });
}

export function useDeleteProject() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return useMutation({
    mutationFn: (projectId: string) => unwrap(api.DELETE("/api/v1/projects/{project_id}", { params: { path: { project_id: projectId } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.projects(orgId) }),
  });
}

export function useVariables(environmentId: string) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.variables(orgId, environmentId),
    queryFn: (): Promise<VariableOut[]> =>
      unwrap(api.GET("/api/v1/environments/{environment_id}/variables", { params: { path: { environment_id: environmentId } } })),
    enabled: !!orgId && !!environmentId,
    staleTime: STALE.detail,
  });
}

export function useVariableActions(environmentId: string, projectId: string) {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  const refresh = useInvalidateProject(projectId);
  const set = (data: VariableOut[]) => {
    client.setQueryData(qk.variables(orgId, environmentId), data);
    refresh();
  };
  return {
    upsert: useMutation({
      mutationFn: (body: { key: string; value: string; is_secret: boolean; build_time: boolean }) =>
        unwrap(api.PUT("/api/v1/environments/{environment_id}/variables", { params: { path: { environment_id: environmentId } }, body })),
      onSuccess: set,
    }),
    remove: useMutation({
      mutationFn: (key: string) =>
        unwrap(api.DELETE("/api/v1/environments/{environment_id}/variables/{key}", { params: { path: { environment_id: environmentId, key } } })),
      onSuccess: set,
    }),
  };
}

export function useGitHubRepos(enabled: boolean) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.githubRepos(orgId),
    queryFn: (): Promise<GitHubRepoOut[]> => unwrap(api.GET("/api/v1/github/repositories", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId && enabled,
    staleTime: STALE.config,
    retry: false,
  });
}
