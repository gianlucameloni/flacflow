import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("audit finds a missing MP3 and opens the ordinary scoped export preview", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.goto("/#/export");
  const start = page.getByTestId("start-export");
  const run = page.getByTestId("run-view");
  await expect(start).toBeEnabled();
  await start.click();
  await expect(run).toHaveAttribute("data-status", "done", { timeout: 30_000 });

  const filename = listFiles(state.exportMp3).find((file) => file.endsWith(".mp3"))!;
  const missing = path.join(state.exportMp3, filename);
  fs.unlinkSync(missing);
  const flacFiles = listFiles(state.exportFlac).filter((file) => file.endsWith(".flac"));
  const flacTimes = flacFiles.map((file) => fs.statSync(path.join(state.exportFlac, file)).mtimeMs);
  await page.getByRole("button", { name: "New export", exact: true }).click();
  await page.getByRole("button", { name: "Audit FLAC and MP3 exports" }).click();
  const dialog = page.getByTestId("export-audit");
  await expect(dialog.getByRole("status")).toHaveText("6 of 6 files checked");
  await expect(dialog.locator('[data-state="missing"]')).toContainText(filename);
  await expect(dialog.locator('[data-state="match"]')).toHaveCount(5);
  expect(fs.existsSync(missing)).toBe(false);

  const narrowed = page.waitForRequest((req) => req.url().endsWith("/api/export/plan") && req.method() === "POST");
  await dialog.getByRole("button", { name: "Preview missing files for this album and format" }).click();
  expect((await narrowed).postDataJSON().destinations).toEqual(["mp3"]);
  await expect(dialog).toHaveCount(0);
  await expect(start).toBeEnabled();
  const submission = page.waitForRequest((req) => req.url().endsWith("/api/export/runs") && req.method() === "POST");
  await start.click();
  const body = (await submission).postDataJSON();
  expect(body.destinations).toEqual(["mp3"]);
  expect(body.album_ids).toEqual([album!.id]);
  expect(body.conflict).toBe("skip");
  await expect(run).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  expect(fs.statSync(missing).size).toBeGreaterThan(0);
  expect(flacFiles.map((file) => fs.statSync(path.join(state.exportFlac, file)).mtimeMs)).toEqual(flacTimes);
});
