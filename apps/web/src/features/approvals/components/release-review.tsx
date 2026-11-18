"use client";

import { BoxIcon, GitCommitHorizontalIcon, GlobeIcon, KeyRoundIcon, RotateCcwIcon, ServerIcon, ShieldCheckIcon } from "lucide-react";
import * as React from "react";

import { CopyButton } from "@/components/copy-button";
import { Hint } from "@/components/hint";
import type { ConfirmationOut } from "@/lib/api/types";
import { formatRelative, plural, shortSha } from "@/lib/format";

interface Payload {
  kind?: string;
  project?: { name?: string };
  environment?: { name?: string; kind?: string };
  server?: { name?: string; host?: string };
  image?: { repository?: string; tag?: string; digest?: string };
  build?: { number?: number };
  commit?: { sha?: string; branch?: string; message?: string };
  domains?: string[];
  configuration?: { variables?: string[]; secrets?: string[]; version?: string };
  replaces?: { number?: number; build_number?: number; image_digest?: string } | null;
  restores?: { number?: number } | null;
}

/** Exactly what a production release will run, as stored and digested by the API. */
export function ReleaseReview({ c }: { c: ConfirmationOut }) {
  const p = c.payload as Payload;
  return (
    <div className="flex flex-col gap-3 text-[13px]" data-qa="release-review">
      <Row icon={BoxIcon} label="Image">
        <span className="font-mono text-[12px] break-all">
          {p.image?.repository}:{p.image?.tag}
          <br />
          <span className="text-muted-foreground">{p.image?.digest}</span>
        </span>
      </Row>
      <Row icon={GitCommitHorizontalIcon} label="Commit">
        <span>
          <span className="font-mono text-[12px]">{shortSha(p.commit?.sha)}</span> on {p.commit?.branch}: {p.commit?.message}
          <span className="text-muted-foreground"> (build #{p.build?.number})</span>
        </span>
      </Row>
      <Row icon={ServerIcon} label="Target">
        <span>
          {p.project?.name} <b>{p.environment?.name}</b> on {p.server?.name} <span className="font-mono text-[12px] text-muted-foreground">({p.server?.host})</span>
        </span>
      </Row>
      <Row icon={GlobeIcon} label="Answers on">
        <span>{p.domains?.length ? p.domains.join(", ") : "No hostname"}</span>
      </Row>
      <Row icon={KeyRoundIcon} label="Configuration">
        <span>
          {plural(p.configuration?.variables?.length ?? 0, "variable")} ({p.configuration?.variables?.join(", ") || "none"}), {plural(p.configuration?.secrets?.length ?? 0, "secret")} (
          {p.configuration?.secrets?.join(", ") || "none"})
        </span>
      </Row>
      <Row icon={RotateCcwIcon} label={p.restores ? "Restores" : "Replaces"}>
        <span>
          {p.restores
            ? `release #${p.restores.number}`
            : p.replaces
              ? `release #${p.replaces.number} (build #${p.replaces.build_number}, ${shortSha(p.replaces.image_digest)})`
              : "Nothing: the first release of this environment"}
        </span>
      </Row>
      <div className="rounded-xl bg-muted/70 p-3">
        <div className="flex items-center gap-1.5 text-[12px] font-medium text-muted-foreground">
          <ShieldCheckIcon className="size-3.5" />
          Digest of exactly this release
          <Hint term="digest" />
        </div>
        <div className="mt-1 flex items-start gap-2">
          <code className="flex-1 font-mono text-[12px] break-all" data-qa="release-digest">
            {c.digest}
          </code>
          <CopyButton value={c.digest} iconOnly label="Copy digest" variant="ghost" />
        </div>
        <div className="mt-1 text-[12px] text-muted-foreground">
          Prepared by {c.requested_by_label} {formatRelative(c.created_at)}, expires {formatRelative(c.expires_at)}.
        </div>
      </div>
    </div>
  );
}

function Row({ icon: Icon, label, children }: { icon: typeof BoxIcon; label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_1fr] gap-3">
      <div className="flex items-center gap-1.5 self-start text-[12.5px] text-muted-foreground">
        <Icon className="size-3.5" />
        {label}
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}
