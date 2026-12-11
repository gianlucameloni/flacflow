import type { Page } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

// DESIGN 18.13: All tracks "Mostra" / "Album" / "Raggruppa", the group headers with the album status, album mode of the panel.

interface Trk {
  id: number;
  album_id: number;
  tags: Record<string, string[]>;
}

async function tracksOf(api: Api, albumId: number) {
  return (await api.json<{ tracks: Trk[] }>("get", `/api/albums/${albumId}/tracks`)).tracks;
}

/** Two albums changed (one track each, the first also loses its DATE); returns the albums. */
async function twoModified(api: Api) {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  const a = await tracksOf(api, albums[0]!.id);
  const b = await tracksOf(api, albums[1]!.id);
  await api.json("post", "/api/tracks/edit", {
    items: [
      { track_id: a[0]!.id, ops: [{ op: "remove", key: "DATE" }, { op: "set", key: "COMMENT", values: ["ux c"] }] },
      { track_id: b[0]!.id, ops: [{ op: "set", key: "COMMENT", values: ["ux c"] }] },
    ],
  });
  return albums;
}

async function openAllTracks(page: Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  await expect(page.getByTestId("track-grid")).toBeVisible();
}

test("Mostra: options with counts, empty ones disabled; Modificate shows only the changed tracks", async ({ page, api }) => {
  await twoModified(api);
  await openAllTracks(page);
  const show = page.getByTestId("show-filter");
  await expect(page.getByTestId("album-filter")).toBeVisible();
  await expect(page.getByTestId("only-problems")).toHaveCount(1); // option, not a checkbox
  await expect(page.locator("input[type=checkbox][data-testid=only-problems]")).toHaveCount(0);
  await expect(show.locator("option")).toHaveCount(5);
  const total = await api.json<{ tracks: unknown[] }>("get", "/api/tracks");
  await expect(page.getByTestId("show-all")).toHaveText(`Tutte (${total.tracks.length})`);
  await expect(page.getByTestId("show-modified")).toHaveText("Modificate (2)");
  await expect(page.getByTestId("show-modified")).toBeEnabled();
  await expect(page.getByTestId("show-missing")).toHaveText(/Obbligatori mancanti \(\d+\)/);
  await expect(page.getByTestId("show-missing")).toBeEnabled(); // the track without DATE
  await expect(page.getByTestId("only-problems")).toHaveText("Problemi integrità (0)");
  await expect(page.getByTestId("only-problems")).toBeDisabled();
  await expect(page.getByTestId("only-suspects")).toHaveText("Sospetti (0)");
  await expect(page.getByTestId("only-suspects")).toBeDisabled();

  await show.selectOption("modified");
  await expect(page.locator("[data-row-id]")).toHaveCount(2);
  await expect(page.getByTestId("track-count")).toContainText("2 /");
  // the choice survives the switch to the album view and back (session only)
  await page.getByRole("tab", { name: "Per album" }).click();
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  await expect(page.getByTestId("show-filter")).toHaveValue("modified");
  await expect(page.locator("[data-row-id]")).toHaveCount(2);

  await page.getByTestId("show-filter").selectOption("missing");
  await expect(page.locator("[data-row-id]").first()).toBeVisible();
  await page.getByTestId("show-filter").selectOption("all");
  expect(await page.locator("[data-row-id]").count()).toBeGreaterThan(2);
});

test("group header: status pill popover, collapse; the header checkbox puts the panel in album mode for that album only", async ({ page, api }) => {
  const albums = await twoModified(api);
  await openAllTracks(page);
  const group = page.locator(`[data-group-id="${albums[1]!.id}"]`);
  await expect(group).toBeVisible();

  // the pill is the album status of the list: it opens the popover with the way to the album
  await group.getByTestId("album-status").click();
  await expect(page.getByTestId("status-open-album")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("status-open-album")).toHaveCount(0);

  // collapse / expand
  const rows = page.locator(`[data-row-id]`);
  const before = await rows.count();
  await group.getByTestId("group-toggle").click();
  await expect.poll(async () => rows.count()).toBeLessThan(before);
  await group.getByTestId("group-toggle").click();
  await expect.poll(async () => rows.count()).toBe(before);

  // header checkbox: the album's tracks are selected and the panel edits the album
  const mine = await tracksOf(api, albums[1]!.id);
  const other = await tracksOf(api, albums[0]!.id);
  await group.getByTestId("group-check").check();
  await expect(page.getByTestId("selection-count")).toContainText(`${mine.length}`);
  const panel = page.getByTestId("side-panel");
  await expect(panel).toHaveAttribute("data-mode", "album");
  const input = panel.getByTestId("field-GENRE").getByRole("textbox", { name: "GENRE" });
  await input.fill("UX C genre");
  await input.press("Enter");
  await expect.poll(async () => (await tracksOf(api, albums[1]!.id)).every((t) => t.tags.GENRE?.[0] === "UX C genre")).toBe(true);
  expect((await tracksOf(api, albums[0]!.id)).some((t) => t.tags.GENRE?.[0] === "UX C genre")).toBe(false);
  expect(other.length).toBeGreaterThan(0);

  // one track more of another album: back to the plain selection panel
  await page.locator(`[data-row-id="${other[0]!.id}"] input[type=checkbox]`).check();
  await expect(panel).not.toHaveAttribute("data-mode", "album");
});

test("the flow buttons are there before the track list has loaded", async ({ page, api }) => {
  await twoModified(api);
  await page.setViewportSize({ width: 1440, height: 900 });
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => (release = r));
  await page.route("**/api/tracks", async (route) => {
    await gate;
    await route.continue();
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  await expect(page.getByTestId("run-pipeline")).toBeVisible();
  await expect(page.getByTestId("go-export")).toBeVisible();
  await expect(page.getByTestId("track-grid")).toHaveCount(0);
  release();
  await expect(page.getByTestId("track-grid")).toBeVisible();
  await expect(page.getByTestId("run-pipeline")).toBeVisible();
});

test("By album: idle row shows the album count and the changed albums", async ({ page, api }) => {
  const albums = await twoModified(api);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  await expect(page.getByTestId("album-count")).toContainText(`${albums.length} album`);
  await expect(page.getByTestId("changed-legend")).toContainText("2 modificati");
});
