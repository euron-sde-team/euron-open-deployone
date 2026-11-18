import { expect, test } from "@playwright/test";

import { ADMIN, watchConsole } from "../helpers";

test.use({ storageState: { cookies: [], origins: [] } });

test("signing in, a wrong password said plainly, and signing out", async ({ page }) => {
  const errors = watchConsole(page);
  await page.goto("/overview");
  await expect(page).toHaveURL(/\/login/);
  await page.locator("#email").fill(ADMIN.email);
  await page.locator("#password").fill("Not-The-Password-1");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByText("Email or password is incorrect")).toBeVisible();
  await page.locator("#password").fill(ADMIN.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByText("Northwind Labs").first()).toBeVisible();
  await page.getByRole("button", { name: /account|PR/i }).first().click();
  await page.getByRole("menuitem", { name: /sign out/i }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(errors.filter((e) => !e.includes("401"))).toEqual([]);
});
