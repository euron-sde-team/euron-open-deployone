"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { api, unwrap } from "@/lib/api/client";
import type { MemberOut, MemberRole, OrgOut } from "@/lib/api/types";
import { qk, STALE } from "@/lib/query-keys";
import { useUiPrefs } from "@/lib/store";

export function useOrgs() {
  return useQuery({
    queryKey: qk.orgs,
    queryFn: (): Promise<OrgOut[]> => unwrap(api.GET("/api/v1/orgs")),
    staleTime: STALE.config,
  });
}

/**
 * The organization the dashboard shows: the one picked last, else the first. Every
 * org-scoped hook takes its id from here, so switching drops every other org's data.
 */
export function useCurrentOrg(): { org: OrgOut | undefined; orgId: string; role: MemberRole | undefined; loading: boolean } {
  const { data, isPending } = useOrgs();
  const stored = useUiPrefs((s) => s.orgId);
  const setOrg = useUiPrefs((s) => s.setOrg);
  const org = data?.find((o) => o.id === stored) ?? data?.[0];
  React.useEffect(() => {
    if (org && org.id !== stored) setOrg(org.id);
  }, [org, stored, setOrg]);
  return { org, orgId: org?.id ?? "", role: org?.role, loading: isPending };
}

export function useCreateOrg() {
  const client = useQueryClient();
  const setOrg = useUiPrefs((s) => s.setOrg);
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/api/v1/orgs", { body: { name } })),
    onSuccess: (org) => {
      setOrg(org.id);
      void client.invalidateQueries({ queryKey: qk.orgs });
    },
  });
}

export function useMembers(orgId: string) {
  return useQuery({
    queryKey: qk.members(orgId),
    queryFn: (): Promise<MemberOut[]> => unwrap(api.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: orgId } } })),
    enabled: !!orgId,
    staleTime: STALE.list,
  });
}

export function useAddMember(orgId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; role: MemberRole; name?: string | null; password?: string | null }) =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: orgId } }, body })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.members(orgId) }),
  });
}

export function useUpdateMember(orgId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: MemberRole }) =>
      unwrap(api.PATCH("/api/v1/orgs/{org_id}/members/{user_id}", { params: { path: { org_id: orgId, user_id: userId } }, body: { role } })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.members(orgId) }),
  });
}

export function useRemoveMember(orgId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(api.DELETE("/api/v1/orgs/{org_id}/members/{user_id}", { params: { path: { org_id: orgId, user_id: userId } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.members(orgId) }),
  });
}
