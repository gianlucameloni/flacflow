import { expect, test } from "./fixtures";
import type { AlbumTracks } from "../src/api/types";

test("filtered tracks keep the selected targets until Visible only is requested", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<AlbumTracks>("get", `/api/albums/${album!.id}/tracks`);
  await page.goto(`/#/album/${album!.id}`);
  const checks = page.locator("[data-row-id] input[type=checkbox]");
  await checks.nth(0).check();
  await checks.nth(1).check();
  await page.keyboard.press("/");
  await page.locator("[data-filter-input]").fill(tracks[0]!.filename);
  await expect(checks).toHaveCount(1);
  await expect(page.getByTestId("hidden-selection")).toContainText("1");
  await page.getByTestId("tools-button").click();
  await expect(page.getByRole("menu")).toContainText("2 tracce");
  await page.getByRole("menuitem", { name: "Imposta un valore…" }).click();
  const bulk = page.getByTestId("bulk-dialog");
  await expect(bulk.getByRole("radio", { name: "Righe selezionate (2) · 1 traccia nascosta" })).toBeChecked();
  await expect(bulk.getByRole("radio", { name: "Tutte le righe visibili (1)" })).not.toBeChecked();
  await page.keyboard.press("Escape");
  const bodyForRules = async () => {
    const preview = page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
    await page.getByTestId("selection-rules").click();
    const ids = (await preview).postDataJSON().track_ids;
    await page.keyboard.press("Escape");
    await expect(page.locator("dialog[open]")).toHaveCount(0);
    return ids;
  };
  expect(await bodyForRules()).toEqual(tracks.slice(0, 2).map(track => track.id));
  await page.getByTestId("selection-visible").click();
  await expect(page.getByTestId("hidden-selection")).toHaveCount(0);
  expect(await bodyForRules()).toEqual([tracks[0]!.id]);
  await page.getByTestId("deselect").click();
  await page.getByTestId("more-button").click();
  await expect(page.getByTestId("advanced-tags")).toContainText("1 traccia");
  await expect(page.getByTestId("advanced-rules")).toHaveCount(0);
  await expect(page.getByTestId("online-validate-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByTestId("album-guide-options").press("ArrowDown");
  await expect(page.getByRole("menu")).toContainText("6 tracce");
  await expect(page.getByRole("menu")).toContainText("5 tracce nascoste");
  await expect(page.getByRole("menu").getByTestId("provider-select")).toBeVisible();
  await expect(page.getByRole("menu").getByTestId("provider-rules-link")).toBeVisible();
});

test("show all tags temporarily reveals a hidden column without changing the saved layout", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  const title = page.locator('[data-col-head="tag:TITLE"]');
  await expect(title).toBeVisible();
  await page.getByTestId("columns-button").click();
  await page.getByRole("menu").locator("label").filter({ hasText: /^TITLE$/ }).locator("input").uncheck();
  await page.keyboard.press("Escape");
  await expect(title).toHaveCount(0);
  await page.getByTestId("columns-button").click();
  await page.getByTestId("show-all-tags").click();
  await expect(title).toBeVisible();
  await page.getByTestId("restore-columns").click();
  await expect(title).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("track-grid")).toBeVisible();
  await expect(title).toHaveCount(0);
});

test("all tracks opens the selected album without offering normalization", async ({ api, page }) => {
  await page.setViewportSize({ width: 1450, height: 910 });
  await api.openWorkspace("Acquisti");
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(page.getByTestId("selection-rules")).toBeInViewport({ ratio: 1 });
  await page.getByTestId("more-button").click();
  await expect(page.getByTestId("advanced-tags")).toBeVisible();
  await expect(page.getByTestId("advanced-direct")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByTestId("selection-album").click();
  await expect(page).toHaveURL(/#\/album\/\d+$/);
});


test("album grouping labels the entire workspace as the default transform scope", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const { tracks } = await api.json<{ tracks: unknown[] }>("get", "/api/tracks");
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-tags").click();
  await page.getByRole("menuitem", { name: "Imposta un valore…" }).click();
  await expect(page.getByTestId("bulk-dialog").getByRole("radio", {
    name: `Tutte le tracce del workspace (${tracks.length})`,
  })).toBeChecked();
});
