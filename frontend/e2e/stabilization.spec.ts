import { expect, test } from "./fixtures";

test("settings search and command palette keep a shareable section link", async ({ page }) => {
  await page.goto("/#/settings?tab=system&section=language");
  const language = page.getByTestId("language-select");
  await language.selectOption("it");
  await expect(language).toHaveValue("it");
  await language.selectOption("auto");
  await expect(language).toHaveValue("auto");
  await page.getByRole("searchbox", { name: "Cerca nelle impostazioni" }).fill("subsonic");
  await expect(page.getByTestId("settings-nav").getByRole("button")).toHaveCount(1);
  await page.getByTestId("settings-nav-library-subsonic").click();
  await expect(page).toHaveURL(/section=subsonic/);
  await page.keyboard.press("Control+k");
  const input = page.getByTestId("command-menu").getByRole("combobox");
  await input.fill("backup");
  await input.press("Enter");
  await expect(page).toHaveURL(/section=backup/);
  await expect(page.getByTestId("section-backup")).toBeVisible();
});

test("a narrow workspace scrolls locally and exposes the active grid cell", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/");
  await expect(page.getByTestId("command-menu-button")).toBeInViewport();
  await expect(page.getByRole("tab", { name: "Tutte le tracce" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  const grid = page.getByRole("grid");
  const cell = grid.locator('[role="gridcell"][data-cell$=":tag:TITLE"]').first();
  await cell.click();
  await expect(grid).toHaveAttribute("aria-activedescendant", (await cell.getAttribute("id"))!);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("Stop confirmation expires when another export starts", async ({ page }) => {
  let id = 100;
  const cancelled: string[] = [];
  const run = () => ({ id, profile_name: "Music", status: "running", totals: { done: 1, total: 3 } });
  await page.route("**/api/export/runs", (route) => route.fulfill({ json: [run()] }));
  await page.route("**/api/export/runs/*", (route) => route.fulfill({ json: run() }));
  await page.route("**/api/export/runs/*/cancel", (route) => {
    cancelled.push(route.request().url());
    return route.fulfill({ json: {} });
  });
  await page.goto("/#/settings?tab=system&section=language");
  await page.getByTestId("job-export").getByRole("button").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  id++;
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.getByTestId("job-export")).toBeVisible();
  expect(cancelled).toEqual([]);
});

test("disconnected events show a notice until the next hello", async ({ page }) => {
  await page.addInitScript(() => {
    class FakeSource extends EventTarget {
      onerror: (() => void) | null = null;
      constructor() {
        super();
        window.addEventListener("test-disconnect", () => this.onerror?.());
        window.addEventListener("test-hello", () => this.dispatchEvent(new Event("hello")));
      }
      close() {}
    }
    Object.defineProperty(window, "EventSource", { value: FakeSource });
  });
  await page.goto("/#/settings?tab=system&section=language");
  await expect(page.getByTestId("language-select")).toBeVisible();
  const notice = page.getByText("Riconnessione in corso…");
  await page.evaluate(() => window.dispatchEvent(new Event("test-disconnect")));
  await expect(notice).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("test-hello")));
  await expect(notice).toBeHidden();
});
