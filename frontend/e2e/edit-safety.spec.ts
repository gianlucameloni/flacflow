import { type Page } from "@playwright/test";
import { type AlbumTracks } from "../src/api/types";
import { type Api, expect, test } from "./fixtures";

async function openAlbum(api: Api, page: Page) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = `/album/${album!.id}`;
  const tracks = async () => (await api.json<AlbumTracks>("get", `/api/albums/${album!.id}/tracks`)).tracks;
  const rows = await tracks();
  const edit = (key: string, value: string) => api.json("post", "/api/tracks/edit", {
    items: rows.map(track => ({ track_id: track.id, ops: [{ op: "set", key, values: [value] }] })),
  });
  await page.goto("/#" + url);
  await expect(page.getByTestId("track-grid")).toBeVisible();
  return { tracks, edit };
}

test("Escape cancels clearing the album and editing multiline lyrics without a write", async ({ api, page }) => {
  await page.setViewportSize({ width: 1440, height: 844 });
  const { tracks, edit } = await openAlbum(api, page);
  await edit("LYRICS", "Original line");
  await page.reload();
  const writes: string[] = [];
  page.on("request", r => { if (r.url().endsWith("/api/tracks/edit")) writes.push(r.url()); });
  const field = page.getByTestId("field-ALBUM").getByRole("textbox");
  for (const value of ["Non salvare", ""]) {
    await field.fill(value);
    await field.press("Escape");
    await expect(field).toHaveValue("Night Signals");
  }
  await page.locator('[data-cell$=":tag:TITLE"]').first().click();
  const lyrics = page.getByTestId("textarea-LYRICS");
  await lyrics.fill("Riga uno\nRiga due");
  await lyrics.press("Escape");
  await expect(lyrics).toHaveValue("Original line");
  for (const track of await tracks()) {
    expect(track.tags.ALBUM).toEqual(["Night Signals"]);
    expect(track.tags.LYRICS).toEqual(["Original line"]);
  }
  expect(writes).toEqual([]);
});

test("a live update preserves the focused draft and a competing edit cannot be overwritten", async ({ page, api }) => {
  const { tracks, edit } = await openAlbum(api, page);
  const album = page.getByTestId("field-ALBUM").getByRole("textbox");
  await album.fill("Sto ancora scrivendo");
  await edit("DATE", "1998");
  await expect(page.getByTestId("field-DATE").getByRole("textbox")).toHaveValue("1998");
  await expect(album).toBeFocused();
  await expect(album).toHaveValue("Sto ancora scrivendo");
  await edit("ALBUM", "Other session");
  await expect(page.locator("h1")).toContainText("Other session");
  await expect(album).toHaveValue("Sto ancora scrivendo");
  const response = page.waitForResponse("**/api/tracks/edit");
  await album.press("Enter");
  expect((await response).status()).toBe(409);
  expect((await tracks()).every(track => track.tags.ALBUM?.[0] === "Other session")).toBe(true);
});

test("Redo cannot apply a different edit made after the click", async ({ api, page }) => {
  const { tracks, edit } = await openAlbum(api, page);
  await edit("ALBUM", "Nome A");
  await api.json("post", "/api/workspace/undo");
  await page.reload();
  const redo = page.getByRole("button", { name: "Ripeti", exact: true });
  await expect(redo).toHaveAttribute("title", /ALBUM/);
  const before = (await tracks()).map(t => t.tags);
  await page.route("**/api/workspace/redo**", async route => {
    await edit("DATE", "1998");
    await api.json("post", "/api/workspace/undo");
    await route.continue();
  }, { times: 1 });
  const response = page.waitForResponse("**/api/workspace/redo**");
  await redo.click();
  expect((await response).status()).toBe(409);
  expect((await tracks()).map(t => t.tags)).toEqual(before);
  await expect(redo).toHaveAttribute("title", /DATE/);
  await redo.click();
  await expect(page.getByTestId("field-DATE").getByRole("textbox")).toHaveValue("1998");
});

for (const artists of [true, false]) {
  test(`Back asks before leaving ${artists ? "artist edits" : "normalization"}`, async ({ api, page }) => {
    await openAlbum(api, page);
    const original = page.url();
    const id = (name: string) => page.getByTestId(name).first();
    if (artists) {
      await id("more-button").click();
      await id("album-artists-menu").click();
      await id("album-artists").getByRole("checkbox", { name: /latini/ }).check();
      await id("credit-variant").fill("Nuovo nome");
      await expect(id("metadata-preview")).toBeVisible();
    } else {
      await id("normalize-album").click();
      await id("norm-include-rules").uncheck();
    }
    const editing = page.url();
    const confirm = id(artists ? "review-confirmation" : "norm-confirm");
    await page.goBack();
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: "Indietro" }).click();
    await expect(page).toHaveURL(editing);
    if (artists) await expect(id("credit-variant")).toHaveValue("Nuovo nome");
    else await expect(id("norm-include-rules")).not.toBeChecked();
    await page.goBack();
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: artists ? "Conferma" : "Scarta", exact: true }).click();
    await expect(page).toHaveURL(original);
    await expect(page.locator("dialog[open]")).toHaveCount(0);
  });
}

test("Back can save the normalization draft before leaving", async ({ api, page }) => {
  await openAlbum(api, page);
  const original = page.url();
  await page.getByTestId("normalize-album").click();
  await page.getByTestId("norm-include-rules").uncheck();
  await page.goBack();
  await page.getByTestId("norm-confirm").getByRole("button", { name: "Salva bozza" }).click();
  await expect(page).toHaveURL(original);
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await page.reload();
  await page.getByTestId("normalize-album").click();
  await expect(page.getByTestId("norm-include-rules")).toBeVisible();
  await expect(page.getByTestId("norm-include-rules")).not.toBeChecked();
});
