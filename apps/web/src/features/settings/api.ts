"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { AuditEntryOut, ConnectionOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";

export function useGitHubConnection() {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.github(orgId),
    queryFn: (): Promise<ConnectionOut> => unwrap(api.GET("/api/v1/github/connection", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.config,
  });
}

export function useGitHubActions() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  const refresh = () => void client.invalidateQueries({ queryKey: qk.github(orgId) });
  return {
    connect: useMutation({
      mutationFn: (token: string) => unwrap(api.PUT("/api/v1/github/connection", { body: { org_id: orgId, token } })),
      onSuccess: refresh,
    }),
    disconnect: useMutation({
      mutationFn: () => unwrap(api.DELETE("/api/v1/github/connection", { params: { query: { org_id: orgId } } })),
      onSuccess: refresh,
    }),
  };
}

export function useAudit(action: string, enabled: boolean) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.audit(orgId, { action }),
    queryFn: async (): Promise<AuditEntryOut[]> =>
      (await unwrap(api.GET("/api/v1/audit", { params: { query: { org_id: orgId, action: action || undefined, limit: 100 } } }))).items,
    enabled: !!orgId && enabled,
    staleTime: STALE.list,
  });
}
