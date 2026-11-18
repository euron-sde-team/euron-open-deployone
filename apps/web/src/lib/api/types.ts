/** Hand-picked aliases onto the generated schema, for readability at call sites. */
import type { components } from "./schema";

type S = components["schemas"];

export type UserOut = S["UserOut"];
export type Role = UserOut["role"];
export type OrgOut = S["OrgOut"];
export type MemberRole = OrgOut["role"];
export type MemberOut = S["MemberOut"];

export type ServerOut = S["ServerOut"];
export type ServerStatus = ServerOut["status"];
export type ServerHealth = S["ServerHealth"];
export type InstallCommand = S["InstallCommand"];

export type ProjectOut = S["ProjectOut"];
export type EnvironmentOut = S["EnvironmentOut"];
export type EnvironmentKind = EnvironmentOut["kind"];
export type RepositoryOut = S["RepositoryOut"];
export type VariableOut = S["VariableOut"];

export type ConnectionOut = S["ConnectionOut"];
export type GitHubRepoOut = S["GitHubRepoOut"];

export type BuildOut = S["BuildOut"];
export type BuildStatus = BuildOut["status"];
export type DeploymentOut = S["DeploymentOut"];
export type DeploymentDetail = S["DeploymentDetail"];
export type DeploymentStatus = DeploymentOut["status"];
export type StepOut = S["StepOut"];

export type ConfirmationOut = S["ConfirmationOut"];
export type ConfirmationStatus = ConfirmationOut["status"];
/**
 * What preparing a production release returns: a ConfirmationOut plus the one-time
 * `confirm_token`. The token exists only in the browser that prepared the release; no later
 * read returns it.
 */
export type ConfirmationCreated = S["ConfirmationCreated"];

export type DomainOut = S["DomainOut"];
export type DomainStatus = DomainOut["status"];

export type OverviewOut = S["OverviewOut"];
export type AuditEntryOut = S["AuditEntryOut"];
export type MetaOut = S["MetaOut"];
export type LogLineOut = S["LogLineOut"];
export type LogPage = S["LogPage"];
