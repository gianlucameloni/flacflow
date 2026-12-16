import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("album notes are visible in the plan and written only beside the FLAC files", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByRole("button", { name: /Note di copertina ·/ }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").last().fill("東京 · liner notes");
  await dialog.getByRole("button", { name: "Salva" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Modifica note", { exact: true })).toBeVisible();
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 30000 });
  const files = listFiles(state.exportFlac).filter(path => path.endsWith("liner-notes.txt"));
  expect(files).toHaveLength(1);
  expect(fs.readFileSync(path.join(state.exportFlac, files[0]!), "utf8")).toBe("東京 · liner notes\n");
  expect(listFiles(state.exportMp3).some(path => path.endsWith("liner-notes.txt"))).toBeFalsy();
});
