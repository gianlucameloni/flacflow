import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("cleanup only discards post-export edits after confirmation and offers re-export", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });

  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("patch", "/api/tracks/tags", {
    track_ids: [tracks[0]!.id], ops: [{ op: "set", key: "TITLE", values: ["Edited after export"] }],
  });
  await page.goto("/#/cleanup");
  await page.getByRole("radio", { name: /Rimuovi dal workspace/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText("Modifiche non esportate");
  await expect(page.getByTestId("cleanup-blocked")).toHaveCount(0);
  await expect(page.getByTestId("cleanup-back")).toHaveText("Riesporta");
  await page.getByTestId("cleanup-run").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Annulla" }).click();
  await expect(page.getByTestId("cleanup-discard-warning")).toBeVisible();
  await page.getByTestId("cleanup-run").click();
  await dialog.getByRole("button", { name: "Scarta modifiche e rimuovi" }).click();
  await expect(page.getByTestId("cleanup-report")).toBeVisible();
});

test("missing output disables delete and identifies the path while keep remains available", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
  const lost = listFiles(state.exportFlac).find((f) => f.endsWith(".flac"))!;
  fs.unlinkSync(path.join(state.exportFlac, lost));
  await page.getByTestId("cleanup-open").click();
  await expect(page.getByRole("radio", { name: /Elimina sorgenti/ })).toBeDisabled();
  await page.getByRole("radio", { name: /Rimuovi dal workspace/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText(path.basename(lost));
  await expect(page.getByTestId("cleanup-run")).toBeEnabled();
});
