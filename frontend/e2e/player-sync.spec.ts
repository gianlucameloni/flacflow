import fs from "node:fs/promises";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { PlayerCopyPreview, PlayerCopyState } from "../src/api/types";

test("updating a recorded player copy requires explicit confirmation", async ({ api, page, state }) => {
  const folders = { source: state.exportFlac, target: state.exportPhone };
  await page.addInitScript((paths) => {
    localStorage.setItem("flacflow.lang", "en");
    localStorage.setItem("flacflow.playerCopy.profiles", JSON.stringify([{ name: "Player", folders: paths }]));
  }, folders);
  const album = path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum");
  const filenames = (await fs.readdir(album)).filter((name) => name.endsWith(".flac"));
  if (!filenames[0] || !filenames[1]) throw new Error("Missing sample audio");
  const source = path.join(state.exportFlac, "Track.flac");
  const target = path.join(state.exportPhone, "Track.flac");
  await fs.copyFile(path.join(album, filenames[0]), source);
  const initial = await api.json<PlayerCopyPreview>("post", "/api/player-copy/preview", folders);
  await api.json("post", "/api/player-copy", { ...folders, token: initial.token });
  await expect.poll(async () => (await api.json<PlayerCopyState>("get", "/api/player-copy")).phase).toBe("done");

  const before = await fs.readFile(target);
  await fs.copyFile(path.join(album, filenames[1]), source);
  await page.goto("/#/tools/player-copy");
  await page.getByLabel("Device profile").selectOption("Player");
  await page.getByRole("checkbox", { name: "Update changed exports previously copied to this player" }).check();
  await page.getByRole("button", { name: "Preview transfer" }).click();
  const preview = page.getByTestId("player-copy-preview");
  await expect(preview.getByTestId("player-copy-update")).toContainText("1 verified update");
  await preview.getByRole("button", { name: "Transfer 1 file" }).click();
  const confirmation = page.getByRole("dialog", { name: "Copy to the selected player folder?" });
  expect(await fs.readFile(target)).toEqual(before);
  await confirmation.getByRole("button", { name: "Transfer 1 file" }).click();
  const expected = await fs.readFile(source);
  await expect.poll(async () => (await fs.readFile(target)).equals(expected)).toBe(true);
});
