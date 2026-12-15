import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });
test("library statistics open a persistent track filter", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Statistics");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByRole("button", { name: "Library statistics" }).click();
    const modal = page.getByRole("dialog");
    await expect(modal).toContainText("Audio files · 6");
    await modal.getByLabel("Use ORIGINALDATE").check();
    await expect(modal).toContainText("Tracks by original decade");
    await modal.getByRole("button", { name: /^FLAC/ }).click();
    await expect(page.getByRole("button", { name: "Format · FLAC" })).toBeVisible();
    await page.reload();
    await page.getByRole("button", { name: "Format · FLAC" }).click();
    await expect(page.getByRole("button", { name: "Format · FLAC" })).toHaveCount(0);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
