import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("main path: purchase -> pipeline -> export -> clean up (Italian UI)", async ({ page, state }) => {
  await page.goto("/");
  await expect(page.getByTestId("catalog-view")).toBeVisible();

  // select the HDtracks album (one album, 96 kHz / 24 bit) and open it via the selection bar
  await page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]').click();
  await page.getByTestId("open-selected").click();
  await expect(page.getByTestId("ws-source")).toHaveText("Acquisti/HDtracks/Aria Nova - Spectrum");
  const row = page.locator("tr[data-album-id]").filter({ hasText: "Spectrum" });
  await expect(row.getByTestId("status-pill")).toHaveText("Regole da applicare");

  // run the pipeline and apply it
  await page.getByTestId("workspace-guide-menu").click();
  await page.getByTestId("run-pipeline").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Applica regole a tutti gli album" })).toBeVisible();
  await expect(dialog.getByText("Prism (192kHz24bit)").first()).toBeVisible();
  await dialog.getByRole("button", { name: "Applica" }).click();
  await expect(dialog).toBeHidden();
  await expect(row.getByTestId("status-pill")).toHaveText("Pronto per l'export");

  // export: the preview lists the six files (FLAC + MP3)
  await page.getByTestId("go-export").click();
  await expect(page.getByRole("heading", { name: "Anteprima e avvio" })).toBeVisible();
  await expect(page.getByTestId("plan-header")).toContainText("6 file da scrivere");
  await page.getByText("Dettaglio dei file (6)").click();
  await expect(page.getByTestId("plan-path").filter({ hasText: "Aria Nova/[2024] Spectrum/01. Prism.flac" })).toBeVisible();
  await expect(page.getByTestId("plan-path").filter({ hasText: "Aria Nova/[2024] Spectrum/01. Prism.mp3" })).toBeVisible();

  await page.getByTestId("start-export").click();
  await expect(page.getByText("Completato", { exact: false }).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("6 verificati")).toBeVisible();

  // the files really are on disk
  const flacs = listFiles(state.exportFlac);
  expect(flacs.filter((f) => f.endsWith(".flac"))).toEqual([
    "Aria Nova/[2024] Spectrum/01. Prism.flac",
    "Aria Nova/[2024] Spectrum/02. Refraction.flac",
    "Aria Nova/[2024] Spectrum/03. Afterimage.flac",
  ].sort());
  const mp3s = listFiles(state.exportMp3).filter((f) => f.endsWith(".mp3"));
  expect(mp3s).toHaveLength(3);
  for (const f of mp3s) expect(fs.statSync(path.join(state.exportMp3, f)).size).toBeGreaterThan(1000);

  // clean up the workspace, keeping the source files
  await page.getByTestId("cleanup-open").click();
  await expect(page).toHaveURL(/#\/cleanup$/);
  const cleanup = page.getByTestId("cleanup-page");
  await cleanup.getByRole("radio", { name: /Conserva originali/ }).check();
  // the job's final state arrives late on purpose: the "workspace closed" event comes first, and the page must
  // still wait for the report instead of leaving (race seen on CI)
  await page.route("**/api/export/cleanup-job", async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });
  await cleanup.getByTestId("cleanup-run").click();
  // a background job: the report appears on the page, then "Continua" lands on the Workspace page
  await expect(page.getByTestId("cleanup-report")).toBeVisible({ timeout: 60_000 });

  // workspace closed: the toast, then the Workspace page; source untouched
  await expect(page.getByText("Workspace pulito. Apri il prossimo acquisto.")).toBeVisible();
  await page.getByTestId("cleanup-continue").click();
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByTestId("catalog-view")).toBeVisible();
  const ws = await (await page.request.get("/api/workspace")).json();
  expect(ws.status).toBe("empty");
  await page.getByTestId("purchases-bell").click();
  const panel = page.getByTestId("purchases-panel");
  await panel.locator("#purchases-tab-processed").click();
  await expect(panel.getByRole("checkbox", { name: "Acquisti/HDtracks", exact: true })).toBeVisible();
  expect(fs.existsSync(path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum"))).toBe(true);
});
