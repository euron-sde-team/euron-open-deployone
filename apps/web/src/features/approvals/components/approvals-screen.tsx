"use client";

import { ShieldCheckIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Hint } from "@/components/hint";
import { PageHeader } from "@/components/page-header";
import { ConfirmationStatusChip } from "@/components/status-chips";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/errors";
import type { ConfirmationOut } from "@/lib/api/types";
import { useCurrentOrg } from "@/features/orgs/api";
import { formatRelative } from "@/lib/format";
import { can } from "@/lib/roles";

import { useCancelRelease, useConfirmations, useConfirmRelease } from "../api";
import { forgetToken, tokenFor } from "../token-store";
import { ReleaseReview } from "./release-review";

export function ApprovalsScreen() {
  const pending = useConfirmations("pending");
  const all = useConfirmations();
  const past = (all.data ?? []).filter((c) => c.status !== "pending").slice(0, 12);
  return (
    <>
      <PageHeader
        title={
          <span className="inline-flex items-center gap-2">
            Approvals <Hint term="confirmation" />
          </span>
        }
        description="Production releases wait here between their two steps. Only the person who prepared one can confirm it, with the one-time token their browser holds."
      />
      {pending.isError ? (
        <Surface>
          <ErrorState error={pending.error} onRetry={() => void pending.refetch()} />
        </Surface>
      ) : !pending.data ? (
        <Skeleton className="h-64 rounded-2xl" />
      ) : pending.data.length === 0 ? (
        <Surface>
          <EmptyState
            icon={ShieldCheckIcon}
            title="Nothing awaiting confirmation"
            description="When an admin prepares a production release from a project's production environment, it waits here until they confirm it."
            action={
              <Link href="/projects" className="text-[13px] font-medium text-primary hover:underline">
                Go to projects
              </Link>
            }
          />
        </Surface>
      ) : (
        <div className="grid gap-4">
          {pending.data.map((c) => (
            <PendingRelease key={c.id} c={c} />
          ))}
        </div>
      )}
      {past.length > 0 && (
        <Surface className="mt-6">
          <SurfaceHeader title="Recent decisions" />
          <div className="divide-y divide-hairline px-5 pb-3">
            {past.map((c) => (
              <div key={c.id} className="flex flex-wrap items-center gap-3 py-2.5 text-[13px]">
                <ConfirmationStatusChip status={c.status} />
                <span className="min-w-0 flex-1 truncate">{c.summary}</span>
                <span className="text-[12px] text-muted-foreground">
                  {c.requested_by_label}, {formatRelative(c.decided_at ?? c.created_at)}
                </span>
                {c.deployment_id && (
                  <Link href={`/deployments/${c.deployment_id}`} className="text-[12.5px] font-medium text-primary hover:underline">
                    Deployment
                  </Link>
                )}
              </div>
            ))}
          </div>
        </Surface>
      )}
    </>
  );
}

function PendingRelease({ c }: { c: ConfirmationOut }) {
  const confirm = useConfirmRelease();
  const cancel = useCancelRelease();
  const router = useRouter();
  const admin = can(useCurrentOrg().role, "admin");
  const [reviewed, setReviewed] = React.useState(false);
  const [token, setToken] = React.useState<string | null>(null);
  React.useEffect(() => setToken(tokenFor(c.id)), [c.id]);
  return (
    <Surface data-qa="pending-release">
      <SurfaceHeader title={c.summary} titleExtra={<ConfirmationStatusChip status={c.status} />} />
      <div className="px-5 pb-5">
        <ReleaseReview c={c} />
        <div className="mt-4 flex flex-wrap items-center gap-3">
          {c.yours && token ? (
            <>
              <label className="flex items-center gap-2 text-[13px]">
                <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} className="size-4 accent-[var(--primary)]" />
                I reviewed exactly what will run
              </label>
              <Button
                size="sm"
                disabled={!reviewed || confirm.isPending}
                onClick={() =>
                  confirm.mutate(
                    { id: c.id, confirm_token: token, digest: c.digest },
                    {
                      onSuccess: (out) => {
                        forgetToken(c.id);
                        toast.success("Confirmed. The release is starting.");
                        if (out.deployment_id) router.push(`/deployments/${out.deployment_id}`);
                      },
                      onError: (e) => toast.error(errorMessage(e)),
                    },
                  )
                }
              >
                Confirm and release
              </Button>
            </>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              {c.yours
                ? "The one-time token for this release lives in the browser tab that prepared it. Cancel it and prepare the release again here to confirm it."
                : `Only ${c.requested_by_label} can confirm this release.`}
            </p>
          )}
          {(c.yours || admin) && (
            <Button size="sm" variant="ghost" className="ml-auto" onClick={() => cancel.mutate(c.id, { onError: (e) => toast.error(errorMessage(e)) })} disabled={cancel.isPending}>
              Cancel release
            </Button>
          )}
        </div>
      </div>
    </Surface>
  );
}
