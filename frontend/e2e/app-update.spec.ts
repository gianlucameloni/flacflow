import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

/** Simulate a server update under an open tab: a new entry script and no old Settings file. */
async function update(page: Page, missing: { times?: number } = {}) {
  let loads = 0;
  page.on("load", () => { loads += 1; });
  await page.goto("/#/");
  await expect(page.getByTestId("source-picker")).toBeVisible();
  await page.route("**/assets/SettingsPage-*.js", route => route.fulfill({ status: 404 }), missing);
  await page.route(url => url.pathname === "/", async route => {
    if (route.request().resourceType() !== "fetch") return route.continue();
    await route.fulfill({ contentType: "text/html", body: '<script type="module" src="./assets/index-new.js"></script>' });
  });
  return () => loads;
}
const open = (page: Page) => page.evaluate(() => { location.hash = "#/settings"; });

test("a page missing after an update reloads the app at the same address", async ({ page }) => {
  const loads = await update(page, { times: 1 });
  await open(page);
  await expect(page.getByRole("heading", { name: "Impostazioni" }).first()).toBeVisible();
  expect(loads()).toBe(2);
  expect(page.url()).toContain("#/settings");
});

test("a page that stays missing reloads once and then explains the update", async ({ page }) => {
  const loads = await update(page);
  await open(page);
  await expect(page.getByRole("alert")).toContainText("FlacFlow è stato aggiornato");
  await page.waitForTimeout(500);
  expect(loads()).toBe(2);
});

test("an update never interrupts playback", async ({ page }) => {
  const loads = await update(page);
  await page.evaluate(() => { navigator.mediaSession.playbackState = "playing"; });
  await open(page);
  await expect(page.getByRole("alert")).toContainText("FlacFlow è stato aggiornato");
  await expect(page.getByRole("button", { name: "Ricarica" })).toBeVisible();
  expect(loads()).toBe(1);
});

test("a failed download without an update keeps the generic error", async ({ page }) => {
  await page.goto("/#/");
  await expect(page.getByTestId("source-picker")).toBeVisible();
  await page.route("**/assets/SettingsPage-*.js", route => route.abort());
  await open(page);
  await expect(page.getByRole("alert")).toContainText("Impossibile visualizzare la pagina");
});
