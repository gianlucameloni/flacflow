import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });
test("filter Library by a credited role", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Credits");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByRole("button", { name: "Artists", exact: true }).click();
    await page.getByRole("button", { name: "All credits" }).click();
    await page.getByRole("button", { name: "Main artist · 6" }).click();
    await expect(page.getByTestId("library-album")).toHaveCount(1);
    await expect(page.getByRole("button", { name: /Main artist: Yuki Tanaka/ })).toBeVisible();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
