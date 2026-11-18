"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { ConfirmationCreated, ConfirmationOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";

export function useConfirmations(status?: ConfirmationOut["status"]) {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.confirmations(orgId, status),
    queryFn: async (): Promise<ConfirmationOut[]> =>
      (await unwrap(api.GET("/api/v1/confirmations", { params: { query: { org_id: orgId, status, limit: 100 } } }))).items,
    enabled: !!orgId,
    staleTime: STALE.live,
    refetchInterval: 10_000,
  });
}

function useRefresh() {
  const client = useQueryClient();
  const { orgId } = useCurrentOrg();
  return () => {
    void client.invalidateQueries({ queryKey: ["o", orgId, "confirmations"] });
    void client.invalidateQueries({ queryKey: ["o", orgId, "deployments"] });
    void client.invalidateQueries({ queryKey: qk.projects(orgId) });
    void client.invalidateQueries({ queryKey: qk.overview(orgId) });
  };
}

/** Step one: describe a production release exactly. Nothing runs yet. */
export function usePrepareRelease() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (body: { kind: "deploy" | "rollback"; environment_id: string; build_id?: string | null; deployment_id?: string | null }) =>
      unwrap(api.POST("/api/v1/confirmations", { body })) as Promise<ConfirmationCreated>,
    onSuccess: refresh,
  });
}

/** Step two: the same person sends back the one-time token and the digest they saw. */
export function useConfirmRelease() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ id, confirm_token, digest }: { id: string; confirm_token: string; digest: string }) =>
      unwrap(api.POST("/api/v1/confirmations/{confirmation_id}/begin", { params: { path: { confirmation_id: id } }, body: { confirm_token, digest } })),
    onSuccess: refresh,
  });
}

export function useCancelRelease() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/v1/confirmations/{confirmation_id}/cancel", { params: { path: { confirmation_id: id } } })),
    onSuccess: refresh,
  });
}
