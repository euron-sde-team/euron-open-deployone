import { expect, test } from "@playwright/test";

import { apiAs, call, demo, expectServed, waitDeployment, watchConsole } from "../helpers";

/**
 * A2 and A5: a deploy from the dashboard clones the repository, runs a real docker build,
 * and starts the container on the demo server; its logs stream into the page live, with
 * the secret it prints redacted (A8). The app then answers over HTTPS with a valid
 * certificate for its hostname (A4).
 */
test("deploying staging builds a real image, streams its logs and serves it over HTTPS (A2, A4, A5, A8)", async ({ page }) => {
  const errors = watchConsole(page);
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId, shop, staging } = await demo(api);
  await page.goto(`/projects/${shop.id}`);
  await page.getByRole("button", { name: "Deploy main" }).click();
  await expect(page.getByText(/queued: building main/)).toBeVisible();

  const latest = await call<{ items: { id: string }[] }>(api, "GET", `/api/v1/deployments?org_id=${orgId}&environment_id=${staging.id}&limit=1`);
  const id = latest.items[0]!.id;
  await page.goto(`/deployments/${id}`);
  await page.getByRole("tab", { name: "Build log" }).click();
  // Real docker build output, as the build daemon produced it.
  await expect(page.locator("[data-qa=log-build]")).toContainText(/Step \d+\/\d+ : FROM busybox/, { timeout: 120_000 });
  await expect(page.locator("[data-qa=log-build]")).toContainText("Pushed registry:5000/northwind-labs/storefront");
  const done = await waitDeployment(api, id);
  expect(done.status).toBe("live");
  await page.reload();
  await expect(page.locator("[data-status=live]").first()).toBeVisible();
  await page.getByRole("tab", { name: "Runtime log" }).click();
  const runtime = page.locator("[data-qa=log-runtime]");
  await expect(runtime).toContainText("listening on :8080");
  await expect(runtime).toContainText("[secret:PAYMENT_API_KEY]");
  await expect(runtime).not.toContainText("pk_test_northwind");
  await expect(page.locator("[data-qa=log-mode]")).toContainText("Live");

  const served = await expectServed(staging.hostname!, /Welcome to Northwind \(staging\)/);
  expect(served.issuer).toMatch(/Pebble/);
  await api.dispose();
  expect(errors).toEqual([]);
});
