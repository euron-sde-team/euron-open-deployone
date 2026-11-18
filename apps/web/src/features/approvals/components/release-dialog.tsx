"use client";

import { ShieldAlertIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { SimpleSelect } from "@/components/ui/select";
import { useBuilds } from "@/features/deployments/api";
import { errorMessage } from "@/lib/api/errors";
import type { ConfirmationCreated, EnvironmentOut } from "@/lib/api/types";
import { formatRelative, shortSha } from "@/lib/format";

import { useConfirmRelease, usePrepareRelease } from "../api";
import { forgetToken, rememberToken } from "../token-store";
import { ReleaseReview } from "./release-review";

/**
 * A production release in two separate steps (acceptance criterion A3): prepare (nothing
 * runs; the API describes exactly what would, with a one-time token and a digest), then
 * confirm with that token and digest. There is no button that does both.
 */
export function ProductionReleaseDialog({
  env,
  projectId,
  open,
  onOpenChange,
  rollbackOf,
}: {
  env: EnvironmentOut;
  projectId: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  rollbackOf?: { id: string; number: number };
}) {
  const builds = useBuilds(projectId);
  const prepare = usePrepareRelease();
  const confirm = useConfirmRelease();
  const router = useRouter();
  const [buildId, setBuildId] = React.useState("");
  const [prepared, setPrepared] = React.useState<ConfirmationCreated | null>(null);
  const [reviewed, setReviewed] = React.useState(false);
  const releasable = (builds.data ?? []).filter((b) => b.status === "succeeded");

  React.useEffect(() => {
    if (!open) {
      setPrepared(null);
      setReviewed(false);
      prepare.reset();
      confirm.reset();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  React.useEffect(() => {
    if (!buildId && releasable[0]) setBuildId(releasable[0].id);
  }, [buildId, releasable]);

  const doPrepare = () =>
    prepare.mutate(
      rollbackOf
        ? { kind: "rollback", environment_id: env.id, deployment_id: rollbackOf.id }
        : { kind: "deploy", environment_id: env.id, build_id: buildId },
      {
        onSuccess: (c) => {
          rememberToken(c.id, c.confirm_token);
          setPrepared(c);
        },
      },
    );

  const doConfirm = () => {
    if (!prepared) return;
    confirm.mutate(
      { id: prepared.id, confirm_token: prepared.confirm_token, digest: prepared.digest },
      {
        onSuccess: (c) => {
          forgetToken(prepared.id);
          toast.success("Confirmed. The release is starting.");
          onOpenChange(false);
          if (c.deployment_id) router.push(`/deployments/${c.deployment_id}`);
        },
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ShieldAlertIcon className="size-5 text-warning" />
            {rollbackOf ? `Roll ${env.name} back to release #${rollbackOf.number}` : `Release to ${env.name}`}
          </DialogTitle>
          <DialogDescription>
            {prepared
              ? "Step 2 of 2. Review exactly what will run. Confirming sends back the one-time token and this digest; if anything changed since, it is refused."
              : "Step 1 of 2. DeployOne describes exactly what would run. Nothing starts until you confirm it in the next step."}
          </DialogDescription>
        </DialogHeader>
        <DialogBody className="grid gap-4">
          {!prepared ? (
            rollbackOf ? (
              <p className="text-[13px] text-muted-foreground">The image of release #{rollbackOf.number} is started again, routed, and the current release is stopped.</p>
            ) : (
              <div className="grid gap-2">
                <label className="text-[13px] font-medium" htmlFor="release-build">
                  Build to release
                </label>
                {releasable.length ? (
                  <SimpleSelect
                    id="release-build"
                    value={buildId}
                    onValueChange={setBuildId}
                    aria-label="Build to release"
                    options={releasable.map((b) => ({
                      value: b.id,
                      label: `#${b.number} ${shortSha(b.commit_sha)} ${b.commit_message.slice(0, 48)} (${formatRelative(b.finished_at)})`,
                    }))}
                  />
                ) : (
                  <p className="text-[13px] text-muted-foreground">No successful build yet. Deploy to staging first: production promotes an image that already exists.</p>
                )}
              </div>
            )
          ) : (
            <>
              <ReleaseReview c={prepared} />
              <label className="flex items-start gap-2 text-[13px]">
                <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} className="mt-0.5 size-4 accent-[var(--primary)]" />
                I reviewed the image digest, the target server and the configuration above.
              </label>
            </>
          )}
          {(prepare.isError || confirm.isError) && <p className="text-[13px] text-danger">{errorMessage(prepare.error ?? confirm.error)}</p>}
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {prepared ? "Leave it pending" : "Cancel"}
          </Button>
          {!prepared ? (
            <Button onClick={doPrepare} disabled={prepare.isPending || (!rollbackOf && !buildId)}>
              {prepare.isPending ? "Preparing..." : "Prepare release"}
            </Button>
          ) : (
            <Button onClick={doConfirm} disabled={!reviewed || confirm.isPending} data-qa="confirm-release">
              {confirm.isPending ? "Confirming..." : "Confirm and release"}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
