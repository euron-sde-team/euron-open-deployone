import { expect, test } from "@playwright/test";

import { apiAs, call, demo, expectServed, watchConsole } from "../helpers";

interface Deployment {
  id: string;
  status: string;
  environment_kind: string;
  confirmation_id: string | null;
  build: { status: string; commit_sha: string | null; image_digest: string | null } | null;
}

/**
 * A13: the demo seed leaves a genuinely working deployment, not an empty state: a server set
 * up over SSH with its agent online, a production release live from a real build (pushed by
 * digest), and its custom domain answering over HTTPS with a certificate from the ACME CA.
 */
test("the seeded demo is a working deployment end to end (A13)", async ({ page }) => {
  test.setTimeout(180_000);
  const errors = watchConsole(page);
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId, production } = await demo(api);

  const servers = await call<{ name: string; status: string; agent: { online: boolean } }[]>(api, "GET", `/api/v1/servers?org_id=${orgId}`);
  const edge = servers.find((s) => s.name === "edge-1");
  expect(edge?.status).toBe("ready");
  expect(edge?.agent.online).toBe(true);

  expect(production.current, "production has a live release").toBeTruthy();
  const live = await call<Deployment>(api, "GET", `/api/v1/deployments/${production.current!.deployment_id}`);
  expect(live.status).toBe("live");
  expect(live.environment_kind).toBe("production");
  expect(live.confirmation_id, "a production release only ever comes through a confirmation").toBeTruthy();
  expect(live.build?.status).toBe("succeeded");
  expect(live.build?.commit_sha).toMatch(/^[0-9a-f]{40}$/);
  expect(live.build?.image_digest).toMatch(/^sha256:[0-9a-f]{64}$/);

  const served = await expectServed("shop.northwind.test", /Northwind/);
  expect(served.issuer).toMatch(/Pebble/);

  await page.goto("/overview");
  await expect(page.getByText("Live environments")).toBeVisible();
  await expect(page.locator("main")).not.toContainText("Nothing here");
  await api.dispose();
  expect(errors).toEqual([]);
});
