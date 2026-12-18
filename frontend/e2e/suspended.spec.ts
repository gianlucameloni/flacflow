import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test("resume a named workspace after reloading the home page", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/");
  await page.getByRole("button", { name: "Sospendi", exact: true }).click();
  await page.getByLabel("Nome del workspace").fill("Da completare");
  await page.getByRole("button", { name: "Salva e sospendi" }).click();
  await expect(page.getByText("Da completare", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Riprendi", exact: true }).click();
  await expect(page.getByTestId("ws-source")).toContainText("Acquisti");
});

test("add another source to an open purchase", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const count = (await api.albums()).length;
  await page.goto("/#/");
  await page.getByRole("button", { name: "Aggiungi sorgente", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Sfoglia" }).first().click();
  await dialog.getByRole("radio", { name: "2026-12 OTOTOY" }).check();
  await dialog.getByRole("button", { name: "Aggiungi al workspace" }).click();
  await expect(dialog).toHaveCount(0);
  expect((await api.albums()).length).toBeGreaterThan(count);
});

test("relink a moved ZIP and resume after freeing space", async ({ api, page, state }) => {
  const zip = path.join(state.source, "First.zip");
  const moved = path.join(state.source, "Second.zip");
  const sample = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c",
    "import sys, zipfile; zipfile.ZipFile(sys.argv[1], 'w').write(sys.argv[2], 'Track.flac')", zip, sample],
  { cwd: path.resolve(import.meta.dirname, "../..") });
  try {
    await api.openWorkspace("First.zip");
    await page.goto("/#/");
    await page.getByRole("button", { name: "Sospendi", exact: true }).click();
    await page.getByRole("button", { name: "Salva e sospendi" }).click();
    await page.getByRole("button", { name: "Libera spazio ZIP" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Libera spazio ZIP" }).click();
    await expect(page.getByRole("button", { name: "Libera spazio ZIP" })).toHaveCount(0);
    fs.renameSync(zip, moved);
    await page.getByRole("button", { name: "Ricollega First.zip" }).click();
    await dialog.getByRole("radio", { name: "Second.zip" }).check();
    await dialog.getByRole("button", { name: "Verifica e ricollega" }).click();
    await expect(page.getByRole("button", { name: "Ricollega Second.zip" })).toBeVisible();
    await page.getByRole("button", { name: "Riprendi", exact: true }).click();
    await dialog.getByRole("button", { name: "Riprendi", exact: true }).click();
    await expect(page.getByTestId("ws-source")).toContainText("Second.zip");
  } finally {
    fs.rmSync(zip, { force: true });
    fs.rmSync(moved, { force: true });
  }
});

test("preview and add a CUE without touching its image", async ({ api, page, state }) => {
  const cue = path.join(state.source, "Extra.cue");
  const image = path.join(state.source, "Extra.flac");
  fs.copyFileSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac"), image);
  const bytes = fs.readFileSync(image);
  try {
    fs.writeFileSync(cue, 'TITLE "Extra album"\nFILE "Extra.flac" WAVE\n TRACK 01 AUDIO\n TITLE "Extra"\n INDEX 01 00:00:00\n');
    await api.openWorkspace("Acquisti/HDtracks");
    const count = (await api.albums()).length;
    await page.goto("/#/");
    await page.getByRole("button", { name: "Aggiungi sorgente", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("radio", { name: "Extra.cue" }).check();
    await expect(dialog.getByText("Extra album", { exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "Aggiungi al workspace" }).click();
    await expect(dialog).toHaveCount(0);
    expect((await api.albums()).length).toBe(count + 1);
    expect(fs.readFileSync(image).equals(bytes)).toBe(true);
  } finally {
    fs.rmSync(cue, { force: true });
    fs.rmSync(image, { force: true });
  }
});
