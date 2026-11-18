import { mkdirSync } from "node:fs";

import { request } from "@playwright/test";

import { ADMIN } from "./helpers";

/** Sign in once as the demo admin and share the session cookie with every suite. */
export default async function globalSetup(): Promise<void> {
  const baseURL = process.env.WEB_URL || "http://localhost:6210";
  mkdirSync(".auth", { recursive: true });
  const ctx = await request.newContext({ baseURL });
  const resp = await ctx.post("/api/v1/auth/login", { data: ADMIN });
  if (!resp.ok()) throw new Error(`demo sign-in failed (${resp.status()}): run make demo first`);
  await ctx.storageState({ path: ".auth/admin.json" });
  await ctx.dispose();
}
