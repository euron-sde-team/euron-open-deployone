"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { LogPage, ServerHealth, ServerOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";
import { inMotion } from "@/lib/status";

export function useServers() {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.servers(orgId),
    queryFn: (): Promise<ServerOut[]> => unwrap(api.GET("/api/v1/servers", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
    refetchInterval: (q) => (q.state.data?.some((s) => inMotion(s.status)) ? 2_000 : 15_000),
  });
}

export function useServer(id: string) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.server(orgId, id),
    queryFn: (): Promise<ServerOut> => unwrap(api.GET("/api/v1/servers/{server_id}", { params: { path: { server_id: id } } })),
    enabled: !!orgId && !!id,
    staleTime: STALE.detail,
    refetchInterval: (q) => (q.state.data && inMotion(q.state.data.status) ? 1_500 : 10_000),
  });
}

export function useServerHealth(id: string, live: boolean) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: [...qk.serverHealth(orgId, id), live],
    queryFn: (): Promise<ServerHealth> =>
      unwrap(api.GET("/api/v1/servers/{server_id}/health", { params: { path: { server_id: id }, query: { live } } })),
    enabled: !!orgId && !!id,
    staleTime: STALE.detail,
  });
}

export function useSetupLog(id: string, follow: boolean) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.setupLog(orgId, id),
    queryFn: (): Promise<LogPage> => unwrap(api.GET("/api/v1/servers/{server_id}/setup-log", { params: { path: { server_id: id } } })),
    enabled: !!orgId && !!id,
    refetchInterval: follow ? 1_000 : false,
  });
}

export interface ServerInput {
  name: string;
  host: string;
  port: number;
  username: string;
  private_key?: string | null;
  base_domain?: string | null;
  labels: string[];
}

export function useCreateServer() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return useMutation({
    mutationFn: (body: ServerInput) => unwrap(api.POST("/api/v1/servers", { body: { ...body, org_id: orgId } })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.servers(orgId) }),
  });
}

export function useServerAction(id: string) {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: qk.server(orgId, id) });
    void client.invalidateQueries({ queryKey: qk.servers(orgId) });
    void client.invalidateQueries({ queryKey: qk.setupLog(orgId, id) });
  };
  return {
    setup: useMutation({
      mutationFn: () => unwrap(api.POST("/api/v1/servers/{server_id}/setup", { params: { path: { server_id: id } } })),
      onSuccess: refresh,
    }),
    installCommand: useMutation({
      mutationFn: () => unwrap(api.POST("/api/v1/servers/{server_id}/install-command", { params: { path: { server_id: id } } })),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: () => unwrap(api.DELETE("/api/v1/servers/{server_id}", { params: { path: { server_id: id } } })),
      onSuccess: () => client.invalidateQueries({ queryKey: qk.servers(orgId) }),
    }),
  };
}
