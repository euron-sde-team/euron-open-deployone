/**
 * Query keys in one place, so invalidation after a mutation names exactly what it
 * touched. Everything inside an organization starts with ["o", orgId], so switching or
 * leaving an organization drops all of it at once.
 */
export const qk = {
  me: ["auth", "me"] as const,
  meta: ["meta"] as const,
  orgs: ["orgs"] as const,

  org: (oid: string) => ["o", oid] as const,
  members: (oid: string) => ["o", oid, "members"] as const,
  overview: (oid: string) => ["o", oid, "overview"] as const,
  servers: (oid: string) => ["o", oid, "servers"] as const,
  server: (oid: string, id: string) => ["o", oid, "server", id] as const,
  serverHealth: (oid: string, id: string) => ["o", oid, "server", id, "health"] as const,
  setupLog: (oid: string, id: string) => ["o", oid, "server", id, "setup-log"] as const,
  projects: (oid: string) => ["o", oid, "projects"] as const,
  project: (oid: string, id: string) => ["o", oid, "project", id] as const,
  variables: (oid: string, envId: string) => ["o", oid, "env", envId, "variables"] as const,
  deployments: (oid: string, filters: object = {}) => ["o", oid, "deployments", filters] as const,
  deployment: (oid: string, id: string) => ["o", oid, "deployment", id] as const,
  builds: (oid: string, projectId?: string) => ["o", oid, "builds", projectId ?? null] as const,
  confirmations: (oid: string, status?: string) => ["o", oid, "confirmations", status ?? null] as const,
  domains: (oid: string) => ["o", oid, "domains"] as const,
  github: (oid: string) => ["o", oid, "github"] as const,
  githubRepos: (oid: string) => ["o", oid, "github", "repos"] as const,
  audit: (oid: string, filters: object = {}) => ["o", oid, "audit", filters] as const,
};

/** How long data stays fresh before a background refetch, by kind. */
export const STALE = {
  /** Something in motion (a release running, a server being set up). */
  live: 2_000,
  /** Lists that change when someone acts: refetched on focus and after mutations. */
  list: 10_000,
  /** One record being looked at. */
  detail: 10_000,
  /** Settings and catalogs that rarely change. */
  config: 60_000,
  static: 300_000,
} as const;
