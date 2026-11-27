/**
 * Curated README screenshots and tour frames from a freshly seeded stack.
 *
 *   make up && make demo
 *   make screenshots     (this script, then ./make-tour.sh for docs/assets/tour.gif)
 *
 * Writes docs/assets/screenshots/NN-name.png and scripts/qa/output/tour/NN.png.
 *
 * Signs in through the real login form (the session is an httpOnly cookie). Releases left
 * pending are cancelled first; the release confirmation and the Approvals captures then
 * prepare a real production release through the dashboard: step 1 runs, nothing is
 * released, and the pending confirmation expires on its own (CONFIRMATION_TTL_S).
 */
import { mkdir } from "node:fs/promises";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE = process.env.QA_BASE ?? "http://localhost:6210";
const ADMIN = process.env.QA_EMAIL ?? "priya.raman@northwind.example";
const PASSWORD = process.env.QA_PASSWORD ?? process.env.DEPLOYONE_DEMO_PASSWORD ?? "";
const CHROME = process.env.CHROME_PATH && existsSync(process.env.CHROME_PATH) ? process.env.CHROME_PATH : undefined;
const SHOTS = path.resolve(HERE, "../../docs/assets/screenshots");
const TOUR = path.resolve(HERE, "output/tour");
const DESKTOP = { width: 1440, height: 900, deviceScaleFactor: 1 };
const PHONE = { width: 390, height: 844, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let tourIndex = 0;

async function settle(page, ms = 900) {
  await page.waitForNetworkIdle({ idleTime: 400, timeout: 20_000 }).catch(() => {});
  await sleep(ms);
}

async function shot(page, name, { tour = true, fullPage = true } = {}) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage });
  if (tour) await page.screenshot({ path: path.join(TOUR, `${String(++tourIndex).padStart(2, "0")}.png`) });
  console.log(`saved ${name}`);
}

async function loginCookie(email) {
  const resp = await fetch(`${BASE}/api/v1/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password: PASSWORD }),
  });
  if (!resp.ok) throw new Error(`sign-in failed (${resp.status}): run make demo first`);
  return resp.headers.get("set-cookie");
}

async function api(cookie, url) {
  const resp = await fetch(`${BASE}${url}`, { headers: { cookie } });
  if (!resp.ok) throw new Error(`GET ${url}: ${resp.status} ${await resp.text()}`);
  return resp.json();
}

/** Cancel releases left pending (the seed leaves one), so Approvals shows the one this
 * run prepares, in the browser tab that holds its token. */
async function cancelPending(cookie, orgId) {
  const page = await api(cookie, `/api/v1/confirmations?org_id=${orgId}&status=pending&limit=50`);
  for (const c of page.items) {
    const resp = await fetch(`${BASE}/api/v1/confirmations/${c.id}/cancel`, { method: "POST", headers: { cookie, "x-d1-csrf": "1" } });
    if (!resp.ok) throw new Error(`cancel ${c.id}: ${resp.status} ${await resp.text()}`);
  }
}

async function resolveIds() {
  const cookie = await loginCookie(ADMIN);
  const org = (await api(cookie, "/api/v1/orgs")).find((o) => o.name === "Northwind Labs");
  if (!org) throw new Error("the demo organization is missing: run make demo");
  const q = `org_id=${org.id}`;
  const projects = await api(cookie, `/api/v1/projects?${q}`);
  const servers = await api(cookie, `/api/v1/servers?${q}`);
  const deps = (await api(cookie, `/api/v1/deployments?${q}&limit=200`)).items;
  const need = (v, what) => {
    if (!v) throw new Error(`the demo has no ${what}: run make demo on a fresh stack`);
    return v;
  };
  await cancelPending(cookie, org.id);
  return {
    shop: need(projects.find((p) => p.slug === "storefront")?.id, "storefront project"),
    edge: need(servers[0]?.id, "server"),
    live: need(deps.find((d) => d.status === "live" && d.environment_kind === "production")?.id, "live production release"),
    failedHealth: need(deps.find((d) => d.failure_stage === "health")?.id, "failed health check"),
  };
}

async function signInForm(page, theme) {
  await page.evaluateOnNewDocument((t) => {
    try {
      localStorage.setItem("theme", t);
    } catch {}
  }, theme);
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle2" });
  await page.type("#email", ADMIN);
  await page.type("#password", PASSWORD);
  await Promise.all([page.waitForNavigation({ waitUntil: "networkidle2" }), page.click("button[type=submit]")]);
}

async function goto(page, urlPath) {
  await page.goto(`${BASE}${urlPath}`, { waitUntil: "networkidle2", timeout: 30_000 });
  await settle(page);
}

/** Click the first button inside `scope` whose text includes `label`. */
async function clickButton(page, label, scope = "body") {
  const done = await page.evaluate(
    (l, s) => {
      const root = document.querySelector(s) ?? document.body;
      const b = [...root.querySelectorAll("button")].find((el) => (el.textContent ?? "").includes(l));
      if (!b) return false;
      b.click();
      return true;
    },
    label,
    scope,
  );
  if (!done) throw new Error(`no "${label}" button in ${scope}`);
}

async function waitForText(page, text, timeout = 20_000) {
  await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout }, text);
}

async function main() {
  await mkdir(SHOTS, { recursive: true });
  await mkdir(TOUR, { recursive: true });
  const ids = await resolveIds();
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] });
  const ctx = await browser.createBrowserContext();

  const page = await ctx.newPage();
  await page.setViewport(DESKTOP);
  await signInForm(page, "light");

  await goto(page, "/overview");
  await shot(page, "01-overview");

  await goto(page, "/projects");
  await shot(page, "02-projects");

  await goto(page, `/projects/${ids.shop}`);
  await shot(page, "03-project");

  // A live production release: its steps and the real build and release logs.
  await goto(page, `/deployments/${ids.live}`);
  await sleep(1500);
  await shot(page, "04-release-logs", { fullPage: false });

  // Step 2 of the production confirmation, prepared for real through the dashboard.
  await goto(page, `/projects/${ids.shop}`);
  await clickButton(page, "Release to production", "[data-qa=env-production]");
  await waitForText(page, "Prepare release");
  await clickButton(page, "Prepare release", "[role=dialog]");
  await waitForText(page, "Step 2 of 2");
  await sleep(800);
  await shot(page, "05-production-confirm", { fullPage: false });
  await clickButton(page, "Leave it pending", "[role=dialog]");
  await settle(page, 500);

  await goto(page, "/approvals");
  await shot(page, "06-approvals");

  await goto(page, `/deployments/${ids.failedHealth}`);
  await sleep(1500);
  await shot(page, "07-failed-health-check", { fullPage: false });

  await goto(page, `/servers/${ids.edge}`);
  await sleep(1000);
  await shot(page, "08-server-setup", { fullPage: false });

  await goto(page, "/settings");
  await page.evaluate(() => {
    const tab = [...document.querySelectorAll("[role=tab]")].find((el) => el.textContent?.includes("Audit log"));
    tab?.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    tab?.click();
  });
  await waitForText(page, "deploy.");
  await settle(page, 600);
  await shot(page, "09-settings-audit", { fullPage: false });
  await page.close();

  // Dark mode: a fresh page so next-themes reads the stored theme before it mounts.
  const dark = await ctx.newPage();
  await dark.setViewport(DESKTOP);
  await dark.emulateMediaFeatures([{ name: "prefers-color-scheme", value: "dark" }]);
  await signInForm(dark, "dark");
  await goto(dark, `/projects/${ids.shop}`);
  await shot(dark, "10-project-dark");
  await dark.close();

  const phone = await ctx.newPage();
  await phone.setViewport(PHONE);
  await signInForm(phone, "light");
  await goto(phone, "/overview");
  await shot(phone, "11-overview-phone", { fullPage: false });
  await phone.close();

  await browser.close();
  console.log(`\nwrote ${tourIndex} tour frames to ${TOUR}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
