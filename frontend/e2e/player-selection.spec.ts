import fs from "node:fs/promises";
import path from "node:path";
import { expect, test } from "./fixtures";

test("select an album folder and a playlist before copying to a player", async ({ page, state }) => {
  await page.addInitScript((folders) => {
    localStorage.setItem("flacflow.lang", "en");
    localStorage.setItem("flacflow.playerCopy.profiles", JSON.stringify([{ name: "Player", folders }]));
  }, { source: state.exportFlac, target: state.exportPhone });
  const samples = path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum");
  const file = (await fs.readdir(samples)).find((name) => name.endsWith(".flac"));
  if (!file) throw new Error("Missing sample audio");
  for (const [album, track] of [["Album A", "First"], ["Album B", "Second"], ["Album B", "Other"]] as const) {
    const folder = path.join(state.exportFlac, album);
    await fs.mkdir(folder, { recursive: true });
    await fs.copyFile(path.join(samples, file), path.join(folder, track + ".flac"));
  }
  await fs.writeFile(path.join(state.exportFlac, "Trip.m3u8"), "#EXTM3U\nAlbum B/Second.flac\n../ignored.flac\n");
  await page.goto("/#/tools/player-copy");
  await page.getByLabel("Device profile").selectOption("Player");
  await page.getByRole("button", { name: "Choose albums or playlists" }).click();
  const dialog = page.getByTestId("player-copy-selection");
  await dialog.getByRole("checkbox", { name: /Album A/ }).check();
  await dialog.getByRole("checkbox", { name: "Trip.m3u8" }).check();
  await dialog.getByRole("button", { name: "Apply", exact: true }).click();
  await page.getByRole("button", { name: "Preview transfer" }).click();
  const preview = page.getByTestId("player-copy-preview");
  await expect(preview.getByTestId("player-copy-missing")).toContainText("2 missing files");
  await expect(preview).toContainText("Skipped 1 playlist entry");

  await preview.getByRole("button", { name: "Copy 2 missing files" }).click();
  await page.getByRole("dialog", { name: "Copy to the selected player folder?" }).getByRole("button", { name: "Copy 2 missing files" }).click();
  await expect(page.getByTestId("player-copy-result")).toContainText("Transfer complete");
  await expect(page.getByTestId("player-copy-result")).toContainText("2 files copied and verified");
  expect(await fs.readdir(path.join(state.exportPhone, "Album A"))).toEqual(["First.flac"]);
  expect(await fs.readdir(path.join(state.exportPhone, "Album B"))).toEqual(["Second.flac"]);
});
