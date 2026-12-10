import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("lyrics: fetch from the (stubbed) LRCLIB, show them, export .lrc for the synced track only", async ({ page, api, state }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);

  await page.getByTestId("more-button").click(); // ⋯
  await page.getByRole("menuitem", { name: "Cerca i testi…" }).click();
  const dialog = page.getByTestId("lyrics-dialog");
  await expect(dialog.getByRole("radio", { name: "Questo album" })).toBeChecked();
  await dialog.getByTestId("lyrics-start").click();

  // started toast, then the summary: 2 found (1 synced) out of 6 tracks, the stub has nothing for the others
  await expect(page.getByText("Ricerca dei testi per 6 tracce")).toBeVisible();
  await expect(page.getByText("Testi: 2 trovati (1 sincronizzati), 0 strumentali, 4 non trovati, 0 errori")).toBeVisible();

  // the LYRICS field of the side panel shows the text of "Opening"
  // (the panel is open by default at 1280 px; open it only when it is not)
  if ((await page.getByTestId("side-aside").count()) === 0) await page.getByTestId("panel-toggle").click();
  await page.getByText("Opening", { exact: true }).first().click();
  await expect(page.getByTestId("field-LYRICS").getByRole("textbox")).toHaveValue(/First line/);

  // export: .lrc only next to the synced track ("Opening"), the plain one gets none
  // the OTOTOY album needs its pipeline before it can be exported
  await api.applyPipeline();
  await page.goto("/#/export");
  await expect(page.getByTestId("plan-header")).toBeVisible();
  await page.getByTestId("start-export").click();
  await expect(page.getByText("Completato").first()).toBeVisible({ timeout: 60_000 });

  for (const root of [state.exportFlac, state.exportMp3]) {
    const lrcs = listFiles(root).filter((f) => f.endsWith(".lrc"));
    expect(lrcs).toHaveLength(1);
    expect(path.basename(lrcs[0]!)).toMatch(/Opening\.lrc$/);
    expect(fs.readFileSync(path.join(root, lrcs[0]!), "utf8")).toContain("First line");
  }
});
