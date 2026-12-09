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
  // the side panel opens on selection and covers the header: close it
  await page.getByRole("button", { name: "Chiudi", exact: true }).click();
  const undo = page.getByRole("button", { name: "Annulla modifica" });
  await expect(undo).toBeEnabled();

  await undo.click();
  await expect(cell).toContainText("Opening");
  await expect(cell).not.toContainText("E2E edit");
  await expect(cell.locator("[data-modified]")).toHaveCount(0);
  await expect(undo).toBeDisabled();
});
