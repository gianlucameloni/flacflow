import { expect, test } from "./fixtures";

interface Coverage {
  albums_total: number;
  tags: { tag: string; level: string; complete: number; partial: number; missing: number; album_ids_partial: number[]; album_ids_missing: number[] }[];
}

test("Tools › Tag coverage: a row per schema tag, a click filters the albums that miss the tag", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  const cov = await api.json<Coverage>("get", "/api/tag-coverage");
  const schema = (await api.json<{ tag_schema: { required: string[]; recommended: string[] } }>("get", "/api/settings/general")).tag_schema;
  expect(cov.albums_total).toBe(albums.length);
  expect(cov.tags.map((r) => r.tag)).toEqual([...schema.required, ...schema.recommended]);

  await page.goto("/#/");
  await page.getByTestId("nav-tools").click();
  await page.getByTestId("tools-menu-tag-coverage").click();
  const dialog = page.getByTestId("coverage-dialog");
  await expect(dialog).toBeVisible();
  const rows = dialog.getByTestId("coverage-row");
  await expect(rows).toHaveCount(cov.tags.length);
  const genre = cov.tags.find((r) => r.tag === "GENRE")!;
  const todo = genre.partial + genre.missing;
  expect(todo).toBeGreaterThan(0); // the e2e library has albums without GENRE
  const genreRow = dialog.locator('[data-testid=coverage-row][data-tag=GENRE]');
  await expect(genreRow).toContainText("GENRE");
  await expect(genreRow.getByRole("img")).toHaveAttribute("aria-label", new RegExp(`GENRE: ${genre.complete} (of|album su) ${cov.albums_total}`));

  await genreRow.click();
  await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(/missing=GENRE/);
  const banner = page.getByTestId("missing-banner");
  await expect(banner).toContainText("GENRE");
  await expect(banner).toContainText(String(todo));
  await expect(page.locator("tr[data-album-id]")).toHaveCount(todo);
  const shown = new Set([...genre.album_ids_missing, ...genre.album_ids_partial]);
  for (const a of albums) await expect(page.locator(`tr[data-album-id="${a.id}"]`)).toHaveCount(shown.has(a.id) ? 1 : 0);

  // linkable: survives a reload
  await page.reload();
  await expect(page.getByTestId("missing-banner")).toBeVisible();
  await expect(page.locator("tr[data-album-id]")).toHaveCount(todo);

  await page.getByTestId("missing-clear").click();
  await expect(page.getByTestId("missing-banner")).toHaveCount(0);
  await expect(page).not.toHaveURL(/missing=/);
  await expect(page.locator("tr[data-album-id]")).toHaveCount(albums.length);
});

test("Enter closes tag coverage only from neutral focus outside IME composition", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/?coverage=1");
  const dialog = page.getByTestId("coverage-dialog");
  const title = dialog.locator("[data-dialog-header] h2");
  await expect(title).toBeFocused();
  await title.dispatchEvent("keydown", { key: "Enter", isComposing: true });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
});
