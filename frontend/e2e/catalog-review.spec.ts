import { expect, test } from "./fixtures";

// Real web client, API, matching, preview, SQLite history and a local HTTP catalog.
test("a confirmed album proposal reaches the writer preview and can be undone", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = `/api/albums/${album!.id}/tracks`;
  const labels = async () => (await api.json<{ tracks: { tags: Record<string, string[]> }[] }>("get", url)).tracks.map(t => t.tags.LABEL);
  const before = await labels();
  await page.goto(`/#/album/${album!.id}?review=online_fill`);
  const row = page.locator('[data-testid="of-row"][data-tag="LABEL"]');
  await expect(row).toContainText("Aurora Records");
  await row.getByRole("checkbox").check();
  const preview = page.getByTestId("metadata-preview");
  await preview.locator("summary").first().click();
  await expect(preview).toContainText("Aurora Records");
  expect(await labels()).toEqual(before);
  await page.getByTestId("review-apply").click();
  await expect.poll(labels).toEqual(Array(6).fill(["Aurora Records"]));
  await api.json("post", "/api/workspace/undo");
  expect(await labels()).toEqual(before);
});
