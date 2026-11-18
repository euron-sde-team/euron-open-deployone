import { expect, test } from "@playwright/test";

import { apiAs, call, demo, onServer, RUN, watchConsole } from "../helpers";

/**
 * A1: register a server over SSH from the dashboard. DeployOne generates the key pair, the
 * person authorizes its public key on the server (here: the stand-in test server, the
 * exact command the dashboard shows), and one click verifies SSH, starts Docker, installs
 * the agent and the proxy. Nobody writes Docker, Nginx or TLS configuration.
 */
test("registering a server over SSH with a generated key (A1)", async ({ page }) => {
  test.setTimeout(420_000);
  const errors = watchConsole(page);
  await page.goto("/servers");
  await page.getByRole("button", { name: "Register a server" }).click();
  await page.getByLabel("Name").fill(`edge-e2e-${RUN}`);
  await page.getByLabel("Address").fill("vps-test");
  await page.getByRole("button", { name: "Register server" }).click();
  await expect(page.getByRole("heading", { name: new RegExp(`edge-e2e-${RUN}`) })).toBeVisible();
  await expect(page.getByText("Step 1: authorize DeployOne")).toBeVisible();

  // What the person runs on their server: the authorize command shown on this page.
  const api = await apiAs("priya.raman@northwind.example");
  const { orgId } = await demo(api);
  const servers = await call<{ id: string; name: string; authorize_command: string }[]>(api, "GET", `/api/v1/servers?org_id=${orgId}`);
  const server = servers.find((s) => s.name === `edge-e2e-${RUN}`)!;
  onServer("deployone-vps-test-1", server.authorize_command);

  await page.getByRole("button", { name: "Verify and install" }).click();
  await expect(page.locator("[data-qa=setup-log]")).toContainText("Connecting to root@vps-test:22", { timeout: 60_000 });
  await expect(page.locator("[data-status=ready]").first()).toBeVisible({ timeout: 360_000 });
  await expect(page.locator("[data-qa=setup-log]")).toContainText("Server ready", { timeout: 30_000 });
  await expect(page.locator("[data-qa=setup-log]")).toContainText("Health-checking Docker");
  const ready = await call<{ status: string; agent: { online: boolean }; docker_version: string }>(api, "GET", `/api/v1/servers/${server.id}`);
  expect(ready.status).toBe("ready");
  expect(ready.agent.online).toBe(true);
  expect(ready.docker_version).toMatch(/^\d+\./);
  expect(onServer("deployone-vps-test-1", "docker inspect -f '{{.State.Running}}' d1-proxy").trim()).toBe("true");
  await api.dispose();
  expect(errors).toEqual([]);
});
