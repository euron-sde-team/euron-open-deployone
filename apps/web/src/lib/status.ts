import type { BuildStatus, ConfirmationStatus, DeploymentStatus, DomainStatus, ServerStatus } from "./api/types";

/** The tone a state is drawn in. Always shown with an icon and a word, never by color alone. */
export type Tone = "success" | "warning" | "danger" | "info" | "primary" | "neutral";

interface Look {
  label: string;
  tone: Tone;
}

export const DEPLOYMENT: Record<DeploymentStatus, Look> = {
  queued: { label: "Queued", tone: "neutral" },
  building: { label: "Building", tone: "primary" },
  releasing: { label: "Releasing", tone: "primary" },
  live: { label: "Live", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  superseded: { label: "Superseded", tone: "neutral" },
  rolled_back: { label: "Rolled back", tone: "warning" },
  refused: { label: "Refused", tone: "danger" },
};

export const BUILD: Record<BuildStatus, Look> = {
  queued: { label: "Queued", tone: "neutral" },
  cloning: { label: "Cloning", tone: "primary" },
  building: { label: "Building", tone: "primary" },
  pushing: { label: "Pushing", tone: "primary" },
  succeeded: { label: "Built", tone: "success" },
  failed: { label: "Build failed", tone: "danger" },
};

export const SERVER: Record<ServerStatus, Look> = {
  pending: { label: "Awaiting key", tone: "neutral" },
  connecting: { label: "Connecting", tone: "primary" },
  installing: { label: "Installing", tone: "primary" },
  ready: { label: "Ready", tone: "success" },
  offline: { label: "Offline", tone: "warning" },
  failed: { label: "Setup failed", tone: "danger" },
};

export const CONFIRMATION: Record<ConfirmationStatus, Look> = {
  pending: { label: "Awaiting confirmation", tone: "warning" },
  executing: { label: "Releasing", tone: "primary" },
  executed: { label: "Released", tone: "success" },
  failed: { label: "Release failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
};

export const DOMAIN: Record<DomainStatus, Look> = {
  pending: { label: "Waiting for a release", tone: "neutral" },
  issuing: { label: "Issuing certificate", tone: "primary" },
  active: { label: "Certificate active", tone: "success" },
  failed: { label: "Certificate failed", tone: "danger" },
};

export function look<T extends string>(table: Record<T, Look>, status: string): Look {
  return table[status as T] ?? { label: status, tone: "neutral" };
}

/** States in motion: views poll quickly while anything is in one. */
export function inMotion(status: string): boolean {
  return ["queued", "building", "releasing", "cloning", "pushing", "connecting", "installing", "issuing", "executing"].includes(status);
}

export const KIND_LABEL: Record<string, string> = { development: "Development", staging: "Staging", production: "Production" };
