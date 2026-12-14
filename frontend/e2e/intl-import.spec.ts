import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test("import recovery previews safe and skipped tags, then stays resolved through reload and undo", async ({ page, api, state }) => {
  const folder = path.join(state.source, "Imported originals");
  fs.mkdirSync(folder, { recursive: true });
  const source = path.join(folder, "01.flac");
  execFileSync("ffmpeg", [
    "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
    "-metadata", "TITLE=First Love", "-metadata", "TITLE_ORIGINAL=初恋",
    "-metadata", "ALBUM=Spring", "-metadata", "ALBUM_ORIGINAL=春", "-metadata", "ALBUM_INTL=Other title",
    "-c:a", "flac", source,
  ]);
  const bytes = fs.readFileSync(source);
  try {
    await api.openWorkspace("Imported originals");
    await page.goto("/#/");
    const dialog = page.getByTestId("intl-import-dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId("intl-import-row")).toHaveCount(2);
    await page.keyboard.press("Escape");
    await page.reload();
    const notice = page.getByTestId("intl-import-notice");
    await expect(notice).toBeVisible();
    await expect(dialog).toBeHidden();
    await notice.getByRole("button").click();
    await expect(dialog.getByText("Campo saltato perché il valore internazionale esistente è diverso dal valore principale.")).toBeVisible();
    await dialog.getByTestId("intl-import-restore").click();
    await expect(dialog).toHaveCount(0);
    const tags = async () => (await api.json<{ tracks: { tags: Record<string, string[]> }[] }>("get", "/api/tracks")).tracks[0]!.tags;
    await expect.poll(async () => (await tags()).TITLE).toEqual(["初恋"]);
    expect((await tags()).TITLE_INTL).toEqual(["First Love"]);
    expect((await tags()).ALBUM_INTL).toEqual(["Other title"]);
    expect(fs.readFileSync(source)).toEqual(bytes);

    await page.reload();
    await expect(page.getByTestId("intl-import-notice")).toHaveCount(0);
    await page.getByRole("button", { name: "Annulla modifica", exact: true }).click();
    await expect.poll(async () => (await tags()).TITLE).toEqual(["First Love"]);
    await expect(page.getByTestId("intl-import-notice")).toHaveCount(0);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
