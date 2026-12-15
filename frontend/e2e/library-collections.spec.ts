import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryAlbum, LibraryScan, LibraryTrack } from "../src/api/types";

test.use({ locale: "en-US" });

test("manage local playlists, favorites and opt-in Library listening history", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Collections");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    const { items: [release] } = await api.json<{ items: LibraryAlbum[] }>("get", "/api/library/albums");
    const { tracks } = await api.json<{ tracks: LibraryTrack[] }>("get", `/api/library/albums/${release!.id}`);
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    const library = page.getByTestId("library-detail");
    await library.getByRole("button", { name: "Add to queue", exact: true }).click();
    await library.getByRole("button", { name: "Close", exact: true }).click();
    const open = page.getByTestId("player-bar").getByRole("button", { name: "Now playing" });
    await open.click();
    const player = page.getByTestId("player-details");
    const playlist = player.getByTestId("library-playlist");
    await player.getByRole("button", { name: "Add to favorites", exact: true }).click();
    await player.getByText("Favorites", { exact: true }).click();
    await expect(player.getByText("Favorites", { exact: true }).locator("..").getByText("Opening", { exact: true })).toBeVisible();
    const history = player.getByText("Recent listening", { exact: true });
    await history.click();
    const optIn = player.getByLabel("Remember Library tracks played in this browser");
    await expect(optIn).not.toBeChecked();
    await player.getByRole("button", { name: "Play", exact: true }).click();
    await player.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(history.locator("..").getByRole("listitem")).toHaveCount(0);
    await optIn.check();
    await player.getByRole("button", { name: "Play", exact: true }).click();
    await expect(history.locator("..").getByRole("listitem")).toHaveCount(1);
    await player.getByRole("button", { name: "Pause", exact: true }).click();

    const name = player.getByLabel("Playlist name");
    const save = player.getByRole("button", { name: "Save queue as playlist" });
    await name.fill("Night drive");
    await save.click();
    await expect(playlist).toContainText("6 tracks");
    await player.getByTestId("player-queue").getByRole("button", { name: `Remove ${tracks[5]!.title}` }).click();
    await name.fill("NIGHT DRIVE");
    await save.click();
    const replace = page.getByRole("dialog", { name: "Replace playlist “Night drive”?" });
    await replace.getByRole("button", { name: "Cancel" }).click();
    await expect(playlist).toContainText("6 tracks");
    await save.click();
    await replace.getByRole("button", { name: "Replace playlist", exact: true }).click();
    await expect(playlist).toContainText("5 tracks");
    await playlist.getByRole("button", { name: "Rename NIGHT DRIVE" }).click();
    const rename = page.getByRole("dialog", { name: "Rename NIGHT DRIVE" });
    await rename.getByLabel("Playlist name").fill("Night sessions");
    await rename.getByRole("button", { name: "Save", exact: true }).click();
    await expect(playlist).toContainText("Night sessions");

    fs.renameSync(tracks[1]!.path, `${tracks[1]!.path}.moved`);
    await page.reload();
    await open.click();
    await expect(player.getByRole("button", { name: "Remove from favorites", exact: true })).toBeVisible();
    await expect(playlist).toContainText("1 unavailable");
    await playlist.getByText("Playlist tracks", { exact: true }).click();
    await expect(playlist.getByText("File changed or unavailable", { exact: true })).toBeVisible();
    const downloading = page.waitForEvent("download");
    await playlist.getByRole("button", { name: "Export Night sessions as M3U8" }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toBe("Night sessions.m3u8");
    const exported = fs.readFileSync((await download.path())!, "utf8");
    expect(exported).toContain(tracks[0]!.path);
    expect(exported).not.toContain(tracks[1]!.path);
    await playlist.getByRole("button", { name: "Remove Night sessions" }).click();
    await page.getByRole("dialog", { name: "Remove playlist “Night sessions”?" }).getByRole("button", { name: "Remove", exact: true }).click();
    await expect(playlist).toHaveCount(0);
    await history.click();
    await expect(optIn).toBeChecked();
    await expect(history.locator("..").getByRole("listitem")).toHaveCount(1);
    await optIn.uncheck();
    await history.locator("..").getByRole("button", { name: "Clear listening history" }).click();
    await page.getByRole("dialog", { name: "Clear the listening history in this browser?" })
      .getByRole("button", { name: "Clear listening history" }).click();
    await expect(history.locator("..").getByRole("listitem")).toHaveCount(0);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
