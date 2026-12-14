import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test.use({ locale: "en-US" });

test("index, search and play without a workspace, then match a new purchase and forget the index", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Qobuz/Yuki/Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const original = fs.readdirSync(copy);
  try {
    await page.goto("/#/");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByTestId("library-add").click();
    const picker = page.getByTestId("folder-picker");
    await picker.getByRole("button", { name: state.exportFlac, exact: true }).click();
    await picker.getByRole("button", { name: "Choose this folder" }).click();
    const card = page.getByTestId("library-album");
    await expect(card).toContainText("Night Signals");
    await page.getByRole("button", { name: "Check indexed files" }).click();
    await expect(page.getByRole("dialog")).toContainText("Files checked · 6");
    await page.keyboard.press("Escape");
    await page.reload();
    await expect(card).toHaveCount(1);
    const search = page.getByTestId("library-search");
    await search.fill("Not an artist");
    await expect(page.getByText(/No matches\./)).toBeVisible();
    await search.fill("yuki");
    await card.click();
    const dialog = page.getByTestId("library-detail");
    await expect(dialog.getByRole("listitem")).toHaveCount(6);
    let lookups = 0;
    await page.route("**/api/library/tracks/*/similar/*", route => {
      lookups++;
      return route.fulfill({ json: { matched: true, items: [{ id: "5b11f4ce-a62d-471e-81fc-a69a8278c7da", name: "Nirvana", detail: "" }] } });
    });
    const suggestions = dialog.getByTestId("similar-music").first();
    await suggestions.locator("summary").click();
    expect(lookups).toBe(0);
    await suggestions.getByRole("button", { name: "Similar artists" }).click();
    await expect(suggestions.getByRole("link")).toHaveAttribute("href", "https://musicbrainz.org/artist/5b11f4ce-a62d-471e-81fc-a69a8278c7da");
    expect(lookups).toBe(1);
    await dialog.getByRole("button", { name: "Play album" }).click();
    await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Pause");
    await page.getByTestId("player-close").click();
    await api.openWorkspace(purchase);
    await page.goto("/#/");
    const notice = page.getByTestId("library-notice");
    await notice.locator("summary").click();
    await expect(notice).toContainText("Same audio MD5s");
    await notice.getByRole("button", { name: /Qobuz/ }).click();
    await expect(dialog).toContainText(copy);
    await page.keyboard.press("Escape");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByTestId("library-roots").locator("summary").click();
    await page.getByRole("button", { name: "Remove from index" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Remove from index" }).click();
    await expect(card).toHaveCount(0);
    expect(fs.readdirSync(copy)).toEqual(original);
    await expect.poll(() => api.json("get", "/api/library/folders")).toEqual([]);
  } finally {
    for (const root of await api.json<{ id: number; path: string }[]>("get", "/api/library/folders")) {
      if (root.path === state.exportFlac) await api.json("delete", `/api/library/folders/${root.id}`);
    }
  }
});

test("search matching tracks, change album playback scope, and restore a saved track view", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Library exploration/Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: copy });
  try {
    await page.goto("/#/library");
    const search = page.getByTestId("library-search");
    await search.fill("Opening");
    const card = page.getByTestId("library-album");
    await expect(card).toContainText("1 of 6 tracks match");
    await card.click();
    const dialog = page.getByTestId("library-detail");
    await expect(dialog.getByRole("listitem")).toHaveCount(6);
    await dialog.getByRole("checkbox", { name: "Show only matching tracks" }).check();
    await expect(dialog.getByRole("listitem")).toHaveCount(1);
    await dialog.getByRole("button", { name: "Play album", exact: true }).click();
    await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await expect(page.getByTestId("player-next")).toBeEnabled();
    await card.click();
    await dialog.getByRole("button", { name: "Play matching tracks" }).click();
    await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
    await expect(page.getByTestId("player-next")).toBeDisabled();

    await page.getByRole("button", { name: "Album table" }).click();
    await expect(page.getByRole("table").getByRole("button", { name: "Night Signals" })).toBeVisible();
    await page.getByRole("button", { name: "Tracks", exact: true }).click();
    const tracks = page.getByTestId("library-track");
    await expect(tracks).toHaveCount(1);
    await page.getByText("Columns", { exact: true }).click();
    await page.getByRole("checkbox", { name: "File path" }).check();
    await page.getByRole("button", { name: "Save view", exact: true }).click();
    await page.getByRole("textbox", { name: "View name" }).fill("Openings");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await search.clear();
    await expect(tracks).toHaveCount(6);
    await page.getByRole("combobox", { name: "Saved views" }).selectOption("Openings");
    await expect(tracks).toHaveCount(1);
    await page.reload();
    await expect(search).toHaveValue("Opening");
    await expect(page.getByRole("columnheader", { name: "File path" })).toBeVisible();
    await tracks.getByRole("checkbox", { name: "Select Opening" }).check();
    await expect(page.getByRole("button", { name: "Play selection" })).toBeEnabled();
  } finally {
    await api.json("delete", `/api/library/folders/${result.folder_id}`);
  }
});
