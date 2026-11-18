import { expect, test } from "@playwright/test";

import { apiAs, call, demo, expectServed, waitDeployment, watchConsole } from "../helpers";

/**
 * A3, the flagship: a production release needs a second, explicit confirmation by the
 * person who prepared it, with the one-time token and the digest of exactly what runs.
 * There is no other way: the direct route answers 409, and the dashboard has no button
 * that does both steps at once.
 */
test("releasing to production takes two steps, and there is no shortcut (A3)", async ({ page }) => {
  const errors = watchConsole(page);
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId, shop, production } = await demo(api);

  // No shortcut: the direct deploy route refuses production, for every role.
  const refused = await call<{ error: { code: string } }>(api, "POST", "/api/v1/deployments", { environment_id: production.id }, 409);
  expect(refused.error.code).toBe("confirmation_required");
  const forced = await call<{ error: { code: string } }>(api, "POST", "/api/v1/deployments", { environment_id: production.id, force: true }, 422);
  expect(forced.error.code).toBe("validation_error");

  await page.goto(`/projects/${shop.id}`);
  await page.locator("[data-qa=env-production]").getByRole("button", { name: "Release to production" }).click();
  await expect(page.getByText("Step 1 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Prepare release" }).click();
  await expect(page.getByText("Step 2 of 2")).toBeVisible();
  const review = page.locator("[data-qa=release-review]");
  await expect(review).toContainText("sha256:");
  await expect(review).toContainText("edge-1");
  await expect(review).toContainText("PAYMENT_API_KEY");
  const digest = (await page.locator("[data-qa=release-digest]").innerText()).trim();
  expect(digest).toMatch(/^[0-9a-f]{64}$/);
  // The confirm button stays off until the person says they reviewed it.
  await expect(page.locator("[data-qa=confirm-release]")).toBeDisabled();
  await page.getByLabel(/I reviewed the image digest/).check();
  await page.locator("[data-qa=confirm-release]").click();
  await expect(page).toHaveURL(/\/deployments\//);
  const id = page.url().split("/deployments/")[1]!;
  const done = await waitDeployment(api, id);
  expect(done.status).toBe("live");
  await expectServed("shop.northwind.test", /Welcome to Northwind</);

  const audit = await call<{ items: { action: string; details: Record<string, unknown> }[] }>(api, "GET", `/api/v1/audit?org_id=${orgId}&action=deploy.&limit=10`);
  const actions = audit.items.map((e) => e.action);
  expect(actions).toEqual(expect.arrayContaining(["deploy.requested", "deploy.confirmed", "deploy.executed"]));
  expect(audit.items.find((e) => e.action === "deploy.confirmed")?.details.digest).toBe(digest);
  await api.dispose();
  expect(errors).toEqual([]);
});

test("a prepared release waits in Approvals, and only its author can confirm it (A3, A11)", async ({ page, browser }) => {
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId, shop } = await demo(api);
  await page.goto(`/projects/${shop.id}`);
  await page.locator("[data-qa=env-production]").getByRole("button", { name: "Release to production" }).click();
  await page.getByRole("button", { name: "Prepare release" }).click();
  await expect(page.getByText("Step 2 of 2")).toBeVisible();
  await page.getByRole("button", { name: "Leave it pending" }).click();

  // Another admin sees it, but cannot confirm it.
  const other = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const otherPage = await other.newPage();
  const otherEmail = `second-admin-${Date.now()}@northwind.example`;
  await call(api, "POST", `/api/v1/orgs/${orgId}/members`, { email: otherEmail, role: "admin", name: "Second Admin", password: "Second-Admin-1" });
  await otherPage.goto("/login");
  await otherPage.locator("#email").fill(otherEmail);
  await otherPage.locator("#password").fill("Second-Admin-1");
  await otherPage.getByRole("button", { name: /sign in/i }).click();
  await otherPage.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30_000 });
  await otherPage.goto("/approvals");
  await expect(otherPage.locator("[data-qa=pending-release]").first()).toContainText("Only priya.raman@northwind.example can confirm this release");
  await other.close();

  // The author confirms it from Approvals, in the tab that holds its one-time token.
  await page.goto("/approvals");
  const pending = page.locator("[data-qa=pending-release]").first();
  await pending.getByLabel("I reviewed exactly what will run").check();
  await pending.getByRole("button", { name: "Confirm and release" }).click();
  await expect(page).toHaveURL(/\/deployments\//);
  const id = page.url().split("/deployments/")[1]!;
  expect((await waitDeployment(api, id)).status).toBe("live");
  await api.dispose();
});
