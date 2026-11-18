import https from "node:https";
import { execFileSync } from "node:child_process";

import { type APIRequestContext, type Browser, type BrowserContext, expect, type Page, request } from "@playwright/test";

const BASE = process.env.WEB_URL || "http://localhost:6210";
export const MOCK_GITHUB = process.env.MOCK_GITHUB_URL || "http://localhost:6252";
const HTTPS_PORT = Number(process.env.HTTPS_PORT || 6243);
const ACME_ROOT_URL = process.env.ACME_ROOT_URL || "https://127.0.0.1:6215/roots/0";
export const PASSWORD = process.env.E2E_PASSWORD || process.env.DEPLOYONE_DEMO_PASSWORD || "";
export const ADMIN = { email: "priya.raman@northwind.example", password: PASSWORD };
export const DEPLOYER_EMAIL = "daniel.okafor@northwind.example";
export const VIEWER_EMAIL = "lena.fischer@northwind.example";
export const RUN = process.env.E2E_RUN || Date.now().toString(36).slice(-5);

export function watchConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}

async function retrying(fn: () => Promise<import("@playwright/test").APIResponse>) {
  for (let i = 0; i < 10; i++) {
    const resp = await fn();
    if (resp.status() !== 429) return resp;
    await new Promise((r) => setTimeout(r, Number(resp.headers()["retry-after"] ?? "5") * 1000));
  }
  return fn();
}

export async function apiAs(email: string, password = PASSWORD): Promise<APIRequestContext> {
  const ctx = await request.newContext({ baseURL: BASE, extraHTTPHeaders: { "x-d1-csrf": "1" } });
  const resp = await retrying(() => ctx.post("/api/v1/auth/login", { data: { email, password } }));
  expect(resp.status(), await resp.text()).toBe(200);
  return ctx;
}

export async function call<T = unknown>(ctx: APIRequestContext, method: string, path: string, data?: unknown, expected?: number): Promise<T> {
  const resp = await retrying(() => ctx.fetch(path, { method, data }));
  if (expected) expect(resp.status(), `${method} ${path}: ${await resp.text()}`).toBe(expected);
  else expect(resp.status(), `${method} ${path}: ${await resp.text()}`).toBeLessThan(300);
  return (resp.status() === 204 ? null : await resp.json()) as T;
}

export async function signedInContext(browser: Browser, email: string): Promise<{ context: BrowserContext; page: Page }> {
  const api = await apiAs(email);
  const state = await api.storageState();
  await api.dispose();
  const context = await browser.newContext({ storageState: state });
  return { context, page: await context.newPage() };
}

export interface Env {
  id: string;
  name: string;
  kind: string;
  hostname: string | null;
  current: { deployment_id: string; build_number: number } | null;
}
export interface Project {
  id: string;
  slug: string;
  name: string;
  environments: Env[];
}

export async function demo(api: APIRequestContext): Promise<{ orgId: string; shop: Project; staging: Env; production: Env }> {
  const orgs = await call<{ id: string; name: string }[]>(api, "GET", "/api/v1/orgs");
  const org = orgs.find((o) => o.name === "Northwind Labs");
  expect(org, "run make demo first").toBeTruthy();
  const projects = await call<Project[]>(api, "GET", `/api/v1/projects?org_id=${org!.id}`);
  const shop = projects.find((p) => p.slug === "storefront")!;
  return {
    orgId: org!.id,
    shop,
    staging: shop.environments.find((e) => e.name === "staging")!,
    production: shop.environments.find((e) => e.name === "production")!,
  };
}

let root: string | null = null;

/** The ACME test CA's current root certificate (it is generated when the CA starts). */
async function acmeRoot(): Promise<string> {
  if (root) return root;
  root = await new Promise<string>((resolve, reject) => {
    https
      .get(ACME_ROOT_URL, { rejectUnauthorized: false }, (res) => {
        let body = "";
        res.on("data", (c) => (body += c));
        res.on("end", () => resolve(body));
      })
      .on("error", reject);
  });
  return root;
}

/**
 * GET https://<host><path> from the demo server's proxy, verified against the ACME CA's
 * root: a successful answer proves the certificate is real and valid for that hostname.
 */
export async function fetchTls(host: string, path = "/"): Promise<{ status: number; body: string; issuer: string }> {
  const ca = await acmeRoot();
  return new Promise((resolve, reject) => {
    const req = https.request(
      { host: "127.0.0.1", port: HTTPS_PORT, path, servername: host, headers: { host }, ca, timeout: 15_000 },
      (res) => {
        let body = "";
        const cert = (res.socket as import("node:tls").TLSSocket).getPeerCertificate();
        res.on("data", (c) => (body += c));
        res.on("end", () => resolve({ status: res.statusCode ?? 0, body, issuer: String(cert?.issuer?.CN ?? "") }));
      },
    );
    req.on("error", reject);
    req.end();
  });
}

/** Wait until fetchTls succeeds and its body matches. */
export async function expectServed(host: string, pattern: RegExp, timeoutMs = 120_000): Promise<{ issuer: string; body: string }> {
  const deadline = Date.now() + timeoutMs;
  let last = "";
  while (Date.now() < deadline) {
    try {
      const r = await fetchTls(host);
      if (r.status === 200 && pattern.test(r.body)) return r;
      last = `${r.status} ${r.body.slice(0, 120)}`;
    } catch (e) {
      last = String(e);
    }
    await new Promise((r) => setTimeout(r, 2_000));
  }
  throw new Error(`${host} never served ${pattern}: ${last}`);
}

/** Run a command inside a Compose container (the stand-in servers), as an operator would on a real one. */
export function onServer(container: string, command: string): string {
  return execFileSync("docker", ["exec", container, "sh", "-c", command], { encoding: "utf8", timeout: 300_000 });
}

export async function waitDeployment(api: APIRequestContext, id: string, timeoutMs = 240_000): Promise<{ status: string; failure_stage: string | null }> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const d = await call<{ status: string; failure_stage: string | null }>(api, "GET", `/api/v1/deployments/${id}`);
    if (["live", "failed", "refused"].includes(d.status) || Date.now() > deadline) return d;
    await new Promise((r) => setTimeout(r, 1_500));
  }
}
