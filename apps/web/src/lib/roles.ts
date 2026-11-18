import type { EnvironmentKind, MemberRole, Role } from "./api/types";

export function isInstanceAdmin(role: Role | string | null | undefined): boolean {
  return role === "admin";
}

export const MEMBER_ROLES: readonly MemberRole[] = ["viewer", "deployer", "admin"] as const;
const RANK: Record<MemberRole, number> = { viewer: 0, deployer: 1, admin: 2 };

export const ROLE_LABEL: Record<MemberRole, string> = { viewer: "Viewer", deployer: "Deployer", admin: "Admin" };

export const ROLE_DESCRIPTION: Record<MemberRole, string> = {
  viewer: "Sees servers, projects, deployments and logs. Cannot change anything.",
  deployer: "Also builds, deploys and rolls back development and staging, and edits their variables and domains.",
  admin: "Everything, including servers, GitHub, members, the audit log, and the only role that can prepare and confirm production releases.",
};

export function isMemberRole(value: unknown): value is MemberRole {
  return typeof value === "string" && (MEMBER_ROLES as readonly string[]).includes(value);
}

export function roleLabel(role: string | null | undefined): string {
  return isMemberRole(role) ? ROLE_LABEL[role] : "Unknown";
}

/** Whether a role is at least ``needed``. */
export function can(role: string | null | undefined, needed: MemberRole): boolean {
  const have = isMemberRole(role) ? RANK[role] : -1;
  return have >= RANK[needed];
}

/** Who may change an environment of this kind: admins for production, deployers otherwise. */
export function canChangeEnvironment(role: string | null | undefined, kind: EnvironmentKind | string): boolean {
  return can(role, kind === "production" ? "admin" : "deployer");
}
