import fs from "node:fs/promises";
import path from "node:path";
import { expect, test } from "./fixtures";

test("copy to a player keeps subpaths and leaves existing files alone", async ({ page, state }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  const nested = path.join(state.exportFlac, "Artist", "Album");
  await fs.mkdir(nested, { recursive: true });
  const samples = path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum");
  const file = (await fs.readdir(samples)).find((name) => name.endsWith(".flac"));
  if (!file) throw new Error("Missing sample audio");
  await fs.copyFile(path.join(samples, file), path.join(nested, "Track.flac"));
  await fs.copyFile(path.join(samples, file), path.join(state.exportFlac, "Conflict.flac"));
  await fs.writeFile(path.join(state.exportPhone, "Conflict.flac"), "keep this file");

  await page.goto("/#/tools");
  await page.getByRole("link", { name: /Copy to player/ }).first().click();
  const picker = page.getByTestId("folder-picker");
  await page.getByRole("button", { name: "Choose exported audio folder" }).click();
  await picker.getByRole("button", { name: state.exportFlac, exact: true }).click();
  await picker.getByRole("button", { name: "Choose this folder" }).click();
  await page.getByRole("button", { name: "Choose player folder" }).click();
  await picker.getByRole("button", { name: state.exportPhone, exact: true }).click();
  await picker.getByRole("button", { name: "Choose this folder" }).click();

  const check = page.getByRole("button", { name: "Preview transfer" });
  const preview = page.getByTestId("player-copy-preview");
  const copy = preview.getByRole("button", { name: "Copy 1 missing file" });
  // Simulate a destination where the staged and final files must coexist.
  await page.route("**/api/player-copy/preview", async route => {
    const response = await route.fetch();
    const plan = await response.json();
    await route.fulfill({ response, json: { ...plan, free: plan.bytes, required_bytes: plan.bytes * 2 } });
  }, { times: 1 });
  await check.click();
  await expect(preview).toContainText("temporary copy");
  await expect(copy).toBeDisabled();

  await check.click();
  await expect(copy).toBeEnabled();
  await expect(preview.getByTestId("player-copy-missing")).toContainText("1 missing");
  await expect(preview.getByTestId("player-copy-conflict")).toContainText("1 conflict, skipped");
  await copy.click();
  const confirm = page.getByRole("dialog", { name: "Copy to the selected player folder?" });
  await expect(confirm).toContainText(state.exportPhone);
  await confirm.getByRole("button", { name: "Copy 1 missing file" }).click();
  await expect(page.getByTestId("player-copy-result")).toContainText("Transfer complete");
  expect(await fs.readFile(path.join(state.exportPhone, "Artist", "Album", "Track.flac")))
    .toEqual(await fs.readFile(path.join(nested, "Track.flac")));
  expect(await fs.readFile(path.join(state.exportPhone, "Conflict.flac"), "utf8")).toBe("keep this file");
  await check.click();
  await expect(preview).toContainText("0 B to copy");
  await expect(preview.getByRole("button", { name: "Copy 0 missing files" })).toBeDisabled();
});

test("Italian copy to player requires choosing both folders", async ({ page }) => {
  await page.goto("/#/tools/player-copy");
  await expect(page.getByRole("heading", { name: "Copia sul lettore" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Anteprima del trasferimento" })).toBeDisabled();
  await page.getByRole("button", { name: "Scegli la cartella del lettore" }).click();
  await expect(page.getByTestId("folder-picker")).toBeVisible();
  await expect(page.getByTestId("folder-picker").getByRole("button", { name: "Crea", exact: true })).toHaveCount(0);
});
