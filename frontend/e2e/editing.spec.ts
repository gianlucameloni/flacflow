import { expect, test } from "./fixtures";

test("tag edit in the grid is marked as modified and Undo restores it", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);

  const cell = page.locator('[data-cell$=":tag:TITLE"]').first();
  await expect(cell).toContainText("Opening");
  await expect(cell.locator("[data-modified]")).toHaveCount(0);

  await cell.dblclick();
  const editor = page.getByTestId("cell-editor");
  await editor.fill("Opening (E2E edit)");
  await editor.press("Enter");

  await expect(cell.locator('[data-modified="1"]')).toHaveText("Opening (E2E edit)");
  const undo = page.getByRole("button", { name: "Annulla modifica" });
  await expect(undo).toBeEnabled();

  await undo.click();
  await expect(cell).toContainText("Opening");
  await expect(cell).not.toContainText("E2E edit");
  await expect(cell.locator("[data-modified]")).toHaveCount(0);
  await expect(undo).toBeDisabled();
});

for (const key of ["TITLE", "ARTIST"]) {
  test(`a stale ${key} editor cannot silently replace a concurrent edit`, async ({ api, page, context }) => {
    await api.openWorkspace("Acquisti/HDtracks");
    const [album] = await api.albums();
    const other = await context.newPage();
    const cell = `[data-cell$=":tag:${key}"]`;
    for (const tab of [other, page]) {
      await tab.goto(`/#/album/${album!.id}`);
      await tab.locator(cell).first().dblclick();
      await tab.getByTestId("cell-editor").fill(tab === page ? "First tab" : "Second tab");
    }
    for (const tab of [page, other]) {
      const result = tab.waitForResponse(r => r.url().endsWith("/api/tracks/edit"));
      await tab.getByTestId("cell-editor").press("Enter");
      expect((await result).status()).toBe(tab === page ? 200 : 409);
    }
    await expect(other.getByText(key === "TITLE" ? /Il titolo è cambiato/ : /Il campo ARTIST è cambiato/).first()).toBeVisible();
    await other.reload();
    await expect(other.locator(cell).first()).toHaveText("First tab");
  });
}
