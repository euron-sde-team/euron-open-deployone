import { expect, test } from "@playwright/test";

import { apiAs, call, demo, expectServed, waitDeployment, watchConsole } from "../helpers";

/** A7: one click restores an earlier release; the URL answers with that version again. */
test("rolling staging back to an earlier release (A7)", async ({ page }) => {
  const errors = watchConsole(page);
  const api = await apiAs("daniel.okafor@northwind.example");
  const { orgId, staging } = await demo(api);
  const history = await call<{ items: { id: string; status: string; build: { number: number }; can_rollback_to: boolean }[] }>(
    api,
    "GET",
    `/api/v1/deployments?org_id=${orgId}&environment_id=${staging.id}&limit=50`,
  );
  // The first release (v1.0.0, no sale banner) as the target.
  const target = history.items.filter((d) => d.can_rollback_to).at(-1)!;
  expect(target).toBeTruthy();
  await page.goto(`/deployments/${target.id}`);
  await page.locator("[data-qa=rollback]").click();
  await page.getByRole("button", { name: "Roll back" }).click();
  await page.waitForURL((u) => u.pathname.startsWith("/deployments/") && !u.pathname.endsWith(target.id));
  const id = page.url().split("/deployments/")[1]!;
  expect((await waitDeployment(api, id)).status).toBe("live");
  await expectServed(staging.hostname!, /v1\.0\.0/);
  // Roll forward again so later suites see the latest build live.
  const back = await call<{ items: { id: string; can_rollback_to: boolean; build: { number: number } }[] }>(api, "GET", `/api/v1/deployments?org_id=${orgId}&environment_id=${staging.id}&limit=50`);
  const newest = back.items.filter((d) => d.can_rollback_to).sort((a, b) => b.build.number - a.build.number)[0]!;
  const forward = await call<{ id: string }>(api, "POST", `/api/v1/deployments/${newest.id}/rollback`);
  expect((await waitDeployment(api, forward.id)).status).toBe("live");
  await api.dispose();
  expect(errors).toEqual([]);
});
