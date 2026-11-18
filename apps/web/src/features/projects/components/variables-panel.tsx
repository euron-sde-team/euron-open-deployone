"use client";

import { KeyRoundIcon, LockIcon, PlusIcon, Trash2Icon } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { Hint } from "@/components/hint";
import { EnvironmentKindChip } from "@/components/status-chips";
import { Surface, SurfaceHeader } from "@/components/surface";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/errors";
import type { EnvironmentOut } from "@/lib/api/types";
import { formatRelative } from "@/lib/format";
import { canChangeEnvironment } from "@/lib/roles";

import { useVariableActions, useVariables } from "../api";

export function VariablesPanel({ env, projectId, role }: { env: EnvironmentOut; projectId: string; role: string | undefined }) {
  const q = useVariables(env.id);
  const { upsert, remove } = useVariableActions(env.id, projectId);
  const allowed = canChangeEnvironment(role, env.kind);
  const [key, setKey] = React.useState("");
  const [value, setValue] = React.useState("");
  const [secret, setSecret] = React.useState(false);
  const [buildTime, setBuildTime] = React.useState(false);
  return (
    <Surface>
      <SurfaceHeader
        title={
          <span className="flex items-center gap-2">
            {env.name} <EnvironmentKindChip kind={env.kind} />
          </span>
        }
        description="Encrypted at rest. Applies on the next release. Secret values are never shown again and are redacted from every log."
      />
      <div className="px-5 pb-5">
        {!q.data ? (
          <Skeleton className="h-24 w-full" />
        ) : q.data.length === 0 ? (
          <EmptyState compact icon={KeyRoundIcon} title="No variables" description="Add configuration your app reads from its environment, such as a database URL or an API key." />
        ) : (
          <div className="divide-y divide-hairline">
            {q.data.map((v) => (
              <div key={v.key} className="flex items-center gap-3 py-2.5 text-[13px]">
                <span className="w-48 truncate font-mono font-medium">{v.key}</span>
                <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-muted-foreground">
                  {v.is_secret ? (
                    <span className="inline-flex items-center gap-1">
                      <LockIcon className="size-3.5" />
                      secret, set {formatRelative(v.updated_at)}
                    </span>
                  ) : (
                    v.value
                  )}
                </span>
                {v.build_time && <span className="text-[11.5px] text-muted-foreground">build arg</span>}
                {allowed && (
                  <Button size="icon-xs" variant="ghost" aria-label={`Remove ${v.key}`} onClick={() => remove.mutate(v.key, { onError: (e) => toast.error(errorMessage(e)) })}>
                    <Trash2Icon />
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
        {allowed && (
          <form
            className="mt-4 grid gap-3 rounded-xl bg-muted/60 p-3 sm:grid-cols-[1fr_1.4fr_auto]"
            onSubmit={(e) => {
              e.preventDefault();
              upsert.mutate(
                { key: key.trim(), value, is_secret: secret, build_time: buildTime && !secret },
                {
                  onSuccess: () => {
                    toast.success(`${key} saved. It applies on the next release.`);
                    setKey("");
                    setValue("");
                  },
                  onError: (err) => toast.error(errorMessage(err)),
                },
              );
            }}
          >
            <Input value={key} onChange={(e) => setKey(e.target.value)} placeholder="NAME" aria-label="Variable name" className="font-mono" required />
            <Input value={value} onChange={(e) => setValue(e.target.value)} placeholder={secret ? "Secret value (6+ characters)" : "Value"} aria-label="Value" type={secret ? "password" : "text"} />
            <Button type="submit" size="sm" disabled={upsert.isPending}>
              <PlusIcon />
              Save
            </Button>
            <div className="flex flex-wrap items-center gap-4 text-[12.5px] sm:col-span-3">
              <label className="inline-flex items-center gap-2">
                <Switch checked={secret} onCheckedChange={setSecret} aria-label="Secret" />
                Secret <Hint term="secret" />
              </label>
              <label className="inline-flex items-center gap-2">
                <Switch checked={buildTime && !secret} onCheckedChange={setBuildTime} disabled={secret} aria-label="Build argument" />
                Build argument <Hint term="buildTime" />
              </label>
            </div>
          </form>
        )}
      </div>
    </Surface>
  );
}
