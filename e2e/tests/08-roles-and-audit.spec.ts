import { expect, test } from "@playwright/test";

import { apiAs, call, demo, DEPLOYER_EMAIL, signedInContext, VIEWER_EMAIL } from "../helpers";

/** A11: what each role sees and may do; and the admin's audit trail of it all. */
test("viewers see no deploy controls, deployers cannot touch production (A11)", async ({ browser }) => {
  const api = await apiAs("priya.raman@northwind.example");
  const { shop, production, orgId } = await demo(api);

  const viewer = await signedInContext(browser, VIEWER_EMAIL);
  await viewer.page.goto(`/projects/${shop.id}`);
  await expect(viewer.page.getByRole("heading", { name: "Storefront" })).toBeVisible();
  await expect(viewer.page.getByRole("button", { name: "Deploy main" })).toHaveCount(0);
  await expect(viewer.page.getByRole("button", { name: "Release to production" })).toHaveCount(0);
  await viewer.page.goto("/servers");
  await expect(viewer.page.getByText("Only admins register and remove servers.")).toBeVisible();
  await viewer.context.close();

  const deployer = await signedInContext(browser, DEPLOYER_EMAIL);
  await deployer.page.goto(`/projects/${shop.id}`);
  await expect(deployer.page.getByRole("button", { name: "Deploy main" })).toBeVisible();
  await expect(deployer.page.getByRole("button", { name: "Release to production" })).toHaveCount(0);
  await deployer.context.close();

  const deployerApi = await apiAs(DEPLOYER_EMAIL);
  const builds = await call<{ id: string; status: string }[]>(deployerApi, "GET", `/api/v1/builds?org_id=${orgId}&project_id=${shop.id}`);
  const body = { kind: "deploy", environment_id: production.id, build_id: builds.find((b) => b.status === "succeeded")!.id };
  const refused = await call<{ error: { code: string } }>(deployerApi, "POST", "/api/v1/confirmations", body, 403);
  expect(refused.error.code).toBe("insufficient_role");
  const server = await call<{ error: { code: string } }>(deployerApi, "POST", "/api/v1/servers", { org_id: orgId, name: "nope", host: "203.0.113.9" }, 403);
  expect(server.error.code).toBe("insufficient_role");
  await deployerApi.dispose();
  await api.dispose();
});

test("the audit log records releases, confirmations and server setup", async ({ page }) => {
  await page.goto("/settings");
  await page.getByRole("tab", { name: "Audit log" }).click();
  const rows = page.locator("[data-qa=audit-row]");
  await expect(rows.first()).toBeVisible();
  await expect(page.getByText("deploy.confirmed").first()).toBeVisible();
  await expect(page.getByText("server.ready").first()).toBeVisible();
  await expect(page.getByText("deployment.live").first()).toBeVisible();
});
