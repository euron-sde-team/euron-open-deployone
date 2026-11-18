import {
  BanIcon,
  CheckCircle2Icon,
  CircleDashedIcon,
  ClockIcon,
  Loader2Icon,
  RotateCcwIcon,
  ShieldXIcon,
  WifiOffIcon,
  XCircleIcon,
  type LucideIcon,
} from "lucide-react";

import { Chip } from "@/components/ui/chip";
import { cn } from "@/lib/cn";
import { BUILD, CONFIRMATION, DEPLOYMENT, DOMAIN, inMotion, KIND_LABEL, look, SERVER, type Tone } from "@/lib/status";

const ICON: Record<string, LucideIcon> = {
  live: CheckCircle2Icon,
  ready: CheckCircle2Icon,
  succeeded: CheckCircle2Icon,
  active: CheckCircle2Icon,
  executed: CheckCircle2Icon,
  failed: XCircleIcon,
  refused: ShieldXIcon,
  rolled_back: RotateCcwIcon,
  superseded: CircleDashedIcon,
  offline: WifiOffIcon,
  pending: ClockIcon,
  cancelled: BanIcon,
  expired: ClockIcon,
};

function StateChip({ label, tone, status, className }: { label: string; tone: Tone; status: string; className?: string }) {
  const moving = inMotion(status);
  const Icon = moving ? Loader2Icon : (ICON[status] ?? CircleDashedIcon);
  return (
    <Chip tone={tone} className={className} data-status={status}>
      <Icon className={cn(moving && "animate-spin")} aria-hidden />
      {label}
    </Chip>
  );
}

export function DeploymentStatusChip({ status, className }: { status: string; className?: string }) {
  return <StateChip {...look(DEPLOYMENT, status)} status={status} className={className} />;
}

export function BuildStatusChip({ status, className }: { status: string; className?: string }) {
  return <StateChip {...look(BUILD, status)} status={status} className={className} />;
}

export function ServerStatusChip({ status, className }: { status: string; className?: string }) {
  return <StateChip {...look(SERVER, status)} status={status} className={className} />;
}

export function ConfirmationStatusChip({ status, className }: { status: string; className?: string }) {
  return <StateChip {...look(CONFIRMATION, status)} status={status} className={className} />;
}

export function DomainStatusChip({ status, className }: { status: string; className?: string }) {
  return <StateChip {...look(DOMAIN, status)} status={status} className={className} />;
}

/** Production is drawn the same everywhere: it is the one kind that needs a confirmation. */
export function EnvironmentKindChip({ kind, className }: { kind: string; className?: string }) {
  const tone: Tone = kind === "production" ? "warning" : kind === "staging" ? "info" : "neutral";
  return (
    <Chip tone={tone} className={className}>
      {KIND_LABEL[kind] ?? kind}
    </Chip>
  );
}
