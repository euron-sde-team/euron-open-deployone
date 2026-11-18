"use client";

import { useQuery } from "@tanstack/react-query";

import { useCurrentOrg } from "@/features/orgs/api";
import { api, unwrap } from "@/lib/api/client";
import type { OverviewOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";

export function useOverview() {
  const { orgId } = useCurrentOrg();
  return useQuery({
    queryKey: qk.overview(orgId),
    queryFn: (): Promise<OverviewOut> => unwrap(api.GET("/api/v1/overview", { params: { query: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
    refetchInterval: 15_000,
  });
}
