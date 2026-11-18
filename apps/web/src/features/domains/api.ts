"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { DomainOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";
import { inMotion } from "@/lib/status";

export function useDomains() {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.domains(orgId),
    queryFn: (): Promise<DomainOut[]> => unwrap(api.GET("/api/v1/domains", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
    refetchInterval: (q) => (q.state.data?.some((d) => inMotion(d.status)) ? 3_000 : 30_000),
  });
}

export function useDomainActions() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: qk.domains(orgId) });
    void client.invalidateQueries({ queryKey: qk.projects(orgId) });
  };
  return {
    attach: useMutation({
      mutationFn: (body: { environment_id: string; hostname: string }) => unwrap(api.POST("/api/v1/domains", { body })),
      onSuccess: refresh,
    }),
    detach: useMutation({
      mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/domains/{domain_id}", { params: { path: { domain_id: id } } })),
      onSuccess: refresh,
    }),
  };
}
