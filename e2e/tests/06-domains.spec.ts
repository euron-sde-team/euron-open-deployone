import { expect, test } from "@playwright/test";

import { apiAs, demo, expectServed, RUN, watchConsole } from "../helpers";

/** A4: a custom domain gets a real ACME certificate, issued automatically and verified by fetching it. */
test("attaching a domain issues a real certificate for it (A4)", async ({ page }) => {
  test.setTimeout(300_000);
  const errors = watchConsole(page);
  const api = await apiAs("priya.raman@northwind.example");
  const { shop } = await demo(api);
  const host = `preview-${RUN}.northwind.test`;
  await page.goto(`/projects/${shop.id}`);
  await page.getByRole("tab", { name: "Domains" }).click();
  await page.getByLabel("Hostname").fill(host);
  await page.getByRole("button", { name: "Attach domain" }).click();
  const row = page.locator("[data-qa=domain-row]", { hasText: host });
  await expect(row).toBeVisible();
  await expect(row.locator("[data-status=active]")).toBeVisible({ timeout: 240_000 });
  await expect(row).toContainText(/Pebble/);
  const served = await expectServed(host, /Northwind/);
  expect(served.issuer).toMatch(/Pebble/);
  await row.getByRole("button", { name: `Detach ${host}` }).click();
  await expect(row).toHaveCount(0);
  await api.dispose();
  expect(errors).toEqual([]);
});
