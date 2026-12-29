import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

/** MD5 of the PCM ffmpeg decodes from a file: equal for two files that carry the same MP3 frames. */
const pcmMd5 = (file: string) =>
  execFileSync("ffmpeg", ["-v", "error", "-nostdin", "-i", file, "-map", "0:a:0", "-f", "md5", "-"]).toString().trim();

test("lossy purchase: Source column, export only to the MP3 destination, no re-encoding (Italian UI)", async ({ page, api, state }) => {
  await page.goto("/");
  await page.getByTestId("catalog-album").filter({ hasText: "Paper Boats" }).click();
  await page.getByTestId("open-selected").click();
  await expect(page.getByTestId("ws-source")).toHaveText("Acquisti/Amazon/Lena Moss - Paper Boats");

  // Workspace > By album: the Source column says what the files are
  const row = page.locator("tr[data-album-id]").filter({ hasText: "Paper Boats" });
  await expect(row.getByTestId("source-cell")).toHaveText("LossyMP3 320 kbps CBR");
  await expect(row.getByTestId("source-badge")).toHaveText("Lossy");
  await expect(page.getByRole("columnheader", { name: "Sorgente" })).toBeVisible();

  // the album header says the same; the spectral analysis is not applicable to a lossy source
  await row.getByRole("link", { name: "Paper Boats", exact: true }).click();
  await expect(page.getByTestId("album-meta")).toContainText("Lossy · MP3 320 kbps CBR");
  await page.getByTestId("details-toggle").click();
  await expect(page.getByTestId("album-details")).toContainText("Non applicabile (sorgente lossy)");
  await page.keyboard.press("Escape");

  // rules, then the export
  await api.applyPipeline();
  await page.goto("/#/export");
  await expect(page.getByRole("heading", { name: "Anteprima e avvio" })).toBeVisible();
  await expect(page.getByTestId("export-album-row").getByTestId("source-badge")).toHaveText("Lossy");
  await expect(page.getByTestId("plan-header")).toContainText("3 file da scrivere");

  // the preview lists only the MP3 files and says why the other destinations are skipped
  const lossy = page.getByTestId("plan-lossy");
  await expect(lossy).toContainText("Sorgenti lossy: niente ricodifica");
  await expect(lossy).toContainText("Saltato: FLAC");
  await page.getByTestId("plan-notes").locator("summary").click();
  await expect(page.getByTestId("plan-notes")).toContainText("Sorgente lossy: niente ricodifica");
  await expect(page.getByRole("heading", { name: "Dettaglio dei file (3)" })).toBeVisible();
  await expect(page.getByTestId("plan-output")).toHaveCount(3);
  await expect(page.locator('[data-path$=".mp3"]')).toHaveCount(3);
  await expect(page.getByRole("img", { name: "Sorgente lossy: non viene scritta in FLAC" })).toHaveCount(3);

  await page.getByTestId("start-export").click();
  await expect(page.getByText("Completato", { exact: false }).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("3 verificati")).toBeVisible();

  // on disk: three MP3 with the source's audio, nothing for the FLAC destination
  const mp3s = listFiles(state.exportMp3).filter((f) => f.endsWith(".mp3"));
  expect(mp3s).toHaveLength(3);
  expect(listFiles(state.exportFlac)).toEqual([]);
  const src = path.join(state.source, "Acquisti", "Amazon", "Lena Moss - Paper Boats", "01 Folded.mp3");
  const out = mp3s.find((f) => f.includes("Folded"));
  expect(out).toBeTruthy();
  expect(pcmMd5(path.join(state.exportMp3, out!))).toBe(pcmMd5(src));
});
