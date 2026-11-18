"use client";

import { ArrowDownToLineIcon, CircleIcon, SearchIcon } from "lucide-react";
import * as React from "react";

import { Input } from "@/components/ui/input";
import { api, unwrap } from "@/lib/api/client";
import type { LogLineOut } from "@/lib/api/types";
import { cn } from "@/lib/cn";

export type LogKind = "build" | "release" | "runtime";
type Mode = "connecting" | "live" | "polling" | "done";

const MAX_LINES = 5_000;

function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}${path}`;
}

/**
 * A log stream as the server writes it: the WebSocket replays the stream from its first
 * line and then follows it. If a socket cannot be opened (a proxy that does not pass
 * WebSockets), it falls back to polling the history endpoint every two seconds.
 */
export function useLogStream(deploymentId: string, kind: LogKind, follow: boolean) {
  const [lines, setLines] = React.useState<LogLineOut[]>([]);
  const [mode, setMode] = React.useState<Mode>("connecting");

  React.useEffect(() => {
    setLines([]);
    setMode("connecting");
    let closed = false;
    let poll: ReturnType<typeof setInterval> | undefined;
    const startPolling = () => {
      if (closed) return;
      setMode("polling");
      const load = async () => {
        try {
          const page = await unwrap(
            api.GET("/api/v1/deployments/{deployment_id}/logs/history", { params: { path: { deployment_id: deploymentId }, query: { kind } } }),
          );
          if (closed) return;
          setLines(page.lines.slice(-MAX_LINES));
          if (page.done) {
            setMode("done");
            if (poll) clearInterval(poll);
          }
        } catch {
          /* the next tick retries */
        }
      };
      void load();
      if (follow) poll = setInterval(load, 2_000);
    };
    let opened = false;
    const ws = new WebSocket(wsUrl(`/api/v1/deployments/${deploymentId}/logs?kind=${kind}`));
    ws.onopen = () => {
      opened = true;
      setMode("live");
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(String(event.data)) as { type: string } & Partial<LogLineOut>;
      if (msg.type === "line") {
        setLines((prev) => {
          const next = prev.length >= MAX_LINES ? prev.slice(-MAX_LINES + 1) : prev.slice();
          next.push({ id: msg.id ?? "", ts: msg.ts ?? "", stream: msg.stream ?? "stdout", text: msg.text ?? "" });
          return next;
        });
      } else if (msg.type === "done") {
        setMode("done");
      }
    };
    ws.onclose = () => {
      if (!closed && !opened) startPolling();
      else if (!closed) setMode((m) => (m === "done" ? m : "done"));
    };
    return () => {
      closed = true;
      ws.close();
      if (poll) clearInterval(poll);
    };
  }, [deploymentId, kind, follow]);

  return { lines, mode };
}

const STREAM_CLASS: Record<string, string> = {
  stderr: "text-[var(--log-stderr)]",
  system: "text-[var(--log-system)] font-semibold",
  stdout: "",
};

export function LogViewer({
  deploymentId,
  kind,
  follow = true,
  emptyText,
  className,
}: {
  deploymentId: string;
  kind: LogKind;
  follow?: boolean;
  emptyText: string;
  className?: string;
}) {
  const { lines, mode } = useLogStream(deploymentId, kind, follow);
  const [filter, setFilter] = React.useState("");
  const [stick, setStick] = React.useState(true);
  const ref = React.useRef<HTMLDivElement>(null);
  const shown = filter ? lines.filter((l) => l.text.toLowerCase().includes(filter.toLowerCase())) : lines;

  React.useEffect(() => {
    if (stick && ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [shown.length, stick]);

  return (
    <div className={cn("overflow-hidden rounded-xl bg-code-bg text-code-fg", className)} data-qa={`log-${kind}`}>
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px] text-code-muted">
        <span className="inline-flex items-center gap-1.5" data-qa="log-mode">
          <CircleIcon className={cn("size-2.5 fill-current", mode === "live" ? "text-[var(--log-live)]" : mode === "done" ? "text-code-muted" : "text-[var(--log-wait)]")} />
          {mode === "live" ? "Live" : mode === "done" ? "Complete" : mode === "polling" ? "Refreshing every 2s" : "Connecting"}
        </span>
        <span className="tabular">{lines.length.toLocaleString()} lines</span>
        <div className="relative ml-auto w-48">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2" />
          <Input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter lines"
            aria-label="Filter log lines"
            className="h-7 border-transparent bg-white/5 pl-7 text-[12px] text-code-fg shadow-none placeholder:text-code-muted"
          />
        </div>
        <button
          type="button"
          onClick={() => setStick((s) => !s)}
          aria-pressed={stick}
          className={cn("inline-flex h-7 items-center gap-1 rounded-md px-2 hover:bg-white/10", stick && "text-code-fg")}
        >
          <ArrowDownToLineIcon className="size-3.5" />
          Follow
        </button>
      </div>
      <div
        ref={ref}
        onWheel={() => {
          const el = ref.current;
          if (el) setStick(el.scrollHeight - el.scrollTop - el.clientHeight < 40);
        }}
        className="h-[420px] overflow-auto px-3 pb-3 font-mono text-[12px] leading-[1.55]"
        role="log"
        aria-live="polite"
        aria-label={`${kind} log`}
      >
        {shown.length === 0 ? (
          <div className="py-10 text-center text-code-muted">{mode === "connecting" ? "Opening the stream..." : emptyText}</div>
        ) : (
          shown.map((l, i) => (
            <div key={`${l.id}-${i}`} className={cn("break-all whitespace-pre-wrap", STREAM_CLASS[l.stream])}>
              <span className="mr-3 text-code-muted select-none">{l.ts ? l.ts.slice(11, 19) : ""}</span>
              {l.text}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
