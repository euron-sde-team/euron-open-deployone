import { expect, request, test } from "@playwright/test";

import { apiAs, call, demo, expectServed, MOCK_GITHUB, RUN, waitDeployment } from "../helpers";

/** A push to the tracked branch deploys staging through a signed webhook; production never moves. */
test("a push deploys staging and leaves production alone (A2, A3)", async ({ page }) => {
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId, staging, production } = await demo(api);
  const prodBefore = production.current?.deployment_id;
  const git = await request.newContext();
  // The next commit: the latest storefront with this run's id in its banner.
  const resp = await git.post(`${MOCK_GITHUB}/_mock/push`, {
    data: {
      full_name: "northwind/storefront",
      message: `Say hello from run ${RUN}`,
      files: await currentFilesWithBanner(git, RUN),
    },
  });
  expect(resp.ok()).toBeTruthy();
  const pushed = await resp.json();
  const delivery = JSON.parse(pushed.deliveries[0].body);
  expect(delivery.deployments).toHaveLength(1);
  expect(delivery.production_not_deployed).toEqual(["production"]);
  expect((await waitDeployment(api, delivery.deployments[0])).status).toBe("live");
  await expectServed(staging.hostname!, new RegExp(`run ${RUN}`));
  await page.goto("/deployments");
  await expect(page.locator("[data-qa=deployment-row]").first()).toContainText(`Say hello from run ${RUN}`);
  const after = await demo(api);
  expect(after.production.current?.deployment_id).toBe(prodBefore);
  const orgDeps = await call<{ items: { trigger: string }[] }>(api, "GET", `/api/v1/deployments?org_id=${orgId}&limit=1`);
  expect(orgDeps.items[0]!.trigger).toBe("webhook");
  await git.dispose();
  await api.dispose();
});

/** The storefront's files as committed last, with the banner changed to carry the run id. */
async function currentFilesWithBanner(git: import("@playwright/test").APIRequestContext, run: string): Promise<Record<string, string>> {
  const resp = await git.get(`${MOCK_GITHUB}/_mock/files/northwind/storefront`);
  const files = (await resp.json()) as Record<string, string>;
  files["site/index.tpl"] = files["site/index.tpl"]!.replace(/<p class="banner">[^<]*<\/p>/, `<p class="banner">Hello from run ${run}</p>`);
  return files;
}
