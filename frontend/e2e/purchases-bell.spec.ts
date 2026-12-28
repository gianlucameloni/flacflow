import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

test("header bell opens the new purchases and opens one from there", async ({ page, api }) => {
  // a workspace is open: the bell lists the purchases but «Apri» waits for the workspace to be closed
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/settings");
  await page.getByTestId("purchases-bell").click();
  const panel = page.getByTestId("purchases-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("purchases-ws-open")).toBeVisible();
  await expect(panel.getByTestId("purchase-open").first()).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();

  // no workspace: «Apri» in the dialog opens the purchase and goes to the Workspace
  await api.closeWorkspace();
  await page.reload();
  await page.getByTestId("purchases-bell").click();
  const item = page.getByTestId("purchases-panel").getByTestId("purchase-item").filter({ hasText: "HDtracks" });
  await item.getByTestId("purchase-open").click();
  await expect(page.getByTestId("purchases-panel")).toBeHidden();
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByRole("button", { name: "Chiudi workspace" })).toBeVisible({ timeout: 30_000 });
});

test("restore only filtered purchases in one request, toggle all and undo", async ({ page, api }) => {
  const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
  const paths = view.items.map(it => it.path);
  expect(paths.length).toBeGreaterThan(1);
  const stateUrl = "/api/purchases/state";
  try {
    await api.json("post", stateUrl, { paths, state: "ignored" });
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const modal = page.getByTestId("purchases-panel");
    await modal.locator("#purchases-tab-ignored").click();
    const all = modal.getByTestId("purchases-select-all");
    const rows = modal.getByTestId("purchase-item");
    await rows.first().getByRole("checkbox").check();
    await expect(all).toHaveJSProperty("indeterminate", true);
    await all.click();
    await expect(all).toBeChecked();
    await expect(rows.locator("input:checked")).toHaveCount(paths.length);
    await all.click();
    await expect(rows.locator("input:checked")).toHaveCount(0);
    await modal.getByTestId("purchases-search").fill("HDtracks");
    await expect(rows).toHaveCount(1);
    await all.check();
    const calls: string[][] = [];
    page.on("request", r => {
      if (new URL(r.url()).pathname === stateUrl) calls.push(r.postDataJSON().paths);
    });
    await modal.getByTestId("purchases-restore").click();
    await expect(rows).toHaveCount(0);
    expect(calls).toEqual([paths.filter(path => path.includes("HDtracks"))]);
    await modal.getByTestId("purchases-undo").click();
    await expect(rows).toHaveCount(1);
    await modal.getByTestId("purchases-search").clear();
    await all.check();
    await modal.getByTestId("purchases-restore").click();
    await expect(rows).toHaveCount(0);
    expect(calls).toHaveLength(2);
    expect(calls[1].sort()).toEqual([...paths].sort());
    await modal.locator("#purchases-tab-inbox").click();
    await expect(rows).toHaveCount(paths.length);
    await expect(modal.getByTestId("purchases-ignore-all")).toHaveCount(0);
  } finally {
    await api.json("post", stateUrl, { paths, state: "inbox" });
  }
});

test("review previous exports, mark a purchase manually and restore it", async ({ api, page }) => {
  const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
  const path = view.items[0]!.path;
  try {
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const modal = page.getByTestId("purchases-panel");
    await modal.getByTestId("purchases-find").click();
    await expect(modal.getByText(/Corrispondenze complete/)).toBeVisible();
    const item = modal.getByRole("checkbox", { name: path, exact: true });
    await item.check();
    await modal.getByTestId("purchases-mark").click();
    const confirm = page.getByRole("dialog", { name: /Segnare come elaborati/ });
    await expect(confirm.getByText(path)).toBeVisible();
    await confirm.getByRole("button", { name: "Segna come elaborati" }).click();
    await expect(item).toHaveCount(0);
    await modal.locator("#purchases-tab-processed").click();
    await expect(item).toBeVisible();
    await item.check();
    await modal.getByTestId("purchases-restore").click();
    await expect(item).toHaveCount(0);
    await modal.locator("#purchases-tab-inbox").click();
    await expect(item).toBeVisible();
  } finally {
    await api.json("post", "/api/purchases/state", { paths: [path], state: "inbox" });
  }
});

test.describe("previous export progress", () => {
  test.use({ hasTouch: true, locale: "en-US" });

  test("Inbox explains local coverage separately from previous export checks", async ({ api, page }) => {
    const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
    const path = view.items[0]!.path;
    const source = path + "/" + "LongTitle".repeat(22) + ".flac";
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const row = page.getByTestId("purchase-item").filter({ has: page.getByRole("checkbox", { name: path, exact: true }) });
    const details = page.getByTestId("purchase-details");
    const why = row.getByRole("button", { name: /Why is this in the Inbox/ });
    await why.press("Enter");
    await expect(details).toContainText("At the last check");
    await page.keyboard.press("Escape");
    await expect(details).toBeHidden();
    await expect(why).toBeFocused();
    await page.route("**/api/purchases/diagnosis?*", route => route.fulfill({ json: {
      complete: true, covered: 1, total: 3, problems: { changed: [source], unrecorded: [path + "/new.flac"] },
    } }));
    await page.route("**/api/purchases/review", route => route.fulfill({ json: {
      ...view, matches: { [path]: "partial" }, issues: { [path]: { unavailableOutput: [source] } },
    } }));
    await page.getByTestId("purchases-find").click();
    await expect(row).toContainText("Partial match");
    await page.setViewportSize({ width: 390, height: 844 });
    await why.tap();
    await expect(details).toContainText("1 of 3");
    await expect(details).toContainText("new.flac");
    await expect(details).toContainText("Exported copy missing");
    await checkMobileThemes(page, async () => {
      expect(await details.locator("[data-dialog-body]").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await details.getByRole("button", { name: "Close" }).tap();
    await expect(row.getByRole("checkbox")).not.toBeChecked();
  });

  test("a slow check can be stopped, retried and cancelled again during confirmation", async ({ api, page }) => {
    const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
    const path = view.items[0]!.path;
    let attempt = 0;
    let key = "";
    let release = () => {};
    const slow = async (route: import("@playwright/test").Route) => {
      key = route.request().headers()["x-preview-id"]!;
      await new Promise<void>(resolve => { release = resolve; });
      await route.fulfill({ status: 409, json: { detail: { code: "purchases.stopped", params: {} } } });
    };
    await page.route("**/api/purchases/review", async route => {
      attempt++;
      if (attempt === 1) return slow(route);
      if (attempt === 2) return route.fulfill({ status: 503, json: { detail: "Offline" } });
      return route.fulfill({ json: { ...view, matches: { [path]: "full" } } });
    });
    await page.route("**/api/purchases/state", slow);
    await page.route("**/api/purchases/review/*", route => route.fulfill({ json: {
      done: 2, total: 8, completed: 1, purchases: 4, path: path + "/" + "Track".repeat(36) + ".flac",
    } }));
    await page.route("**/api/purchases/review/*/stop", async route => {
      expect(route.request().url()).toContain("/" + key + "/stop");
      await route.fulfill({ json: { cancelled: true } });
      release();
    });
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const find = page.getByTestId("purchases-find");
    const dialog = page.getByTestId("purchase-review-progress");
    const stop = dialog.getByRole("button", { name: "Stop" });
    try {
      await find.click();
      await expect(dialog.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
      await expect(dialog).toContainText("Purchases 1 of 4");
      await expect(dialog).toContainText("Files 2 of 8");
      await page.keyboard.press("Escape");
      await expect(dialog).toBeVisible();
      const first = key;
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: 844 });
        for (const [theme, colorScheme] of [["default", "light"], ["default", "dark"], ["archivio", "light"], ["console", "dark"], ["vetro", "light"]] as const) {
          await page.emulateMedia({ colorScheme });
          await page.evaluate(({ theme, width }) => {
            document.documentElement.dataset.theme = theme;
            document.documentElement.style.fontSize = width === 390 ? "200%" : "";
          }, { theme, width });
          await expect(stop).toBeInViewport();
          expect(await dialog.locator("[data-dialog-body]").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
        }
      }
      await stop.tap();
      await expect(dialog).toHaveCount(0);
      await page.evaluate(() => { document.documentElement.style.fontSize = ""; });
      await page.setViewportSize({ width: 1440, height: 900 });
      await expect(page.getByTestId("purchases-panel")).toContainText("Check stopped");
      await find.click();
      await page.getByRole("button", { name: "Retry", exact: true }).click();
      await page.getByTestId("purchases-mark").click();
      await page.getByRole("dialog", { name: /Mark selected/ }).getByRole("button", { name: "Mark as processed" }).click();
      await expect(dialog).toContainText("Rechecking selected purchases");
      await expect(stop).toBeEnabled();
      expect(key).not.toBe(first);
      await stop.press("Enter");
      await expect(dialog).toHaveCount(0);
      await expect(page.getByRole("checkbox", { name: path, exact: true })).toBeChecked();
    } finally {
      release();
    }
  });
});
