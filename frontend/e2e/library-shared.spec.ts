import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan, SharedCollections, SharedPlaylistDetail } from "../src/api/types";

test.use({ locale: "en-US" });
const shared = "/api/library/shared";

test("share a copy of a private playlist and manage it in a second browser", async ({ api, page, browser, state }) => {
  const root = path.join(state.exportFlac, "Shared");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  const second = await browser.newContext({ baseURL: state.baseURL, locale: "en-US" });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    const library = page.getByTestId("library-detail");
    await library.getByRole("button", { name: "Add to queue", exact: true }).click();
    await library.getByTestId("library-back").click();
    await page.getByTestId("player-bar").getByRole("button", { name: "Now playing" }).click();
    const player = page.getByTestId("player-details");
    await player.getByRole("button", { name: "Add to favorites", exact: true }).click();
    await player.getByLabel("Playlist name").fill("Private road");
    await player.getByRole("button", { name: "Save playlist in this browser", exact: true }).click();
    expect(await api.json<SharedCollections>("get", shared)).toEqual({ playlists: [], favorites: [] });

    await player.getByRole("button", { name: "Copy to profile", exact: true }).click();
    const personal = page.getByRole("dialog", { name: "Save playlist to profile" });
    await personal.getByRole("button", { name: "Save", exact: true }).click();
    await expect(personal).toHaveCount(0);
    await player.getByRole("button", { name: "Add to profile favorites", exact: true }).click();
    await expect(player.getByRole("button", { name: "Remove from profile favorites", exact: true })).toBeVisible();
    expect(await api.json<SharedCollections>("get", shared)).toEqual({ playlists: [], favorites: [] });
    const mine = await api.json<SharedCollections>("get", shared + "?profile_id=1");
    expect(mine.playlists[0]?.name).toBe("Private road");
    expect(mine.favorites).toHaveLength(1);
    await player.getByRole("button", { name: "Share a copy of Private road" }).click();
    const sharing = page.getByRole("dialog", { name: "Share playlist on this server" });
    await sharing.getByLabel("Playlist name").fill("Shared road");
    await sharing.getByRole("button", { name: "Share playlist", exact: true }).click();
    await expect(sharing).toHaveCount(0);
    await player.getByRole("button", { name: "Add to shared favorites", exact: true }).click();
    await expect(player.getByRole("button", { name: "Remove from shared favorites", exact: true })).toBeVisible();
    await expect(player.getByRole("button", { name: "Remove from favorites", exact: true })).toBeVisible();

    const viewer = await second.newPage();
    await viewer.goto("/#/library");
    await viewer.getByRole("button", { name: "Shared collections", exact: true }).click();
    const dialog = viewer.getByRole("dialog", { name: "Shared collections" });
    await expect(dialog.getByText("Private road", { exact: true })).toHaveCount(0);
    await dialog.getByRole("button", { name: /Shared road/ }).click();
    await expect(dialog.getByText("Opening", { exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "Edit shared playlist", exact: true }).click();
    const edit = viewer.getByRole("dialog", { name: "Edit shared playlist" });
    await edit.getByRole("button", { name: "Move Opening down" }).click();
    await edit.getByLabel("Playlist name").fill("Shared sessions");
    await edit.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialog.getByRole("button", { name: /Shared sessions/ })).toBeVisible();
    const { playlists: [stored] } = await api.json<SharedCollections>("get", shared);
    const detail = await api.json<SharedPlaylistDetail>("get", `${shared}/playlists/${stored!.id}`);
    expect(detail.items[0]!.item!.title).not.toBe("Opening");
    expect(detail.items[1]!.item!.title).toBe("Opening");

    await dialog.getByRole("button", { name: "Shared favorites" }).click();
    await expect(dialog.getByText("Opening", { exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "Remove from shared favorites" }).click();
    await expect(dialog.getByText("There are no shared favorites.")).toBeVisible();
    await expect(player.getByTestId("library-playlist")).toContainText("Private road");
  } finally {
    await second.close();
    const personal = await api.json<SharedCollections>("get", shared + "?profile_id=1");
    for (const list of personal.playlists) {
      await api.json("delete", `${shared}/playlists/${list.id}?revision=${list.revision}&profile_id=1`);
    }
    for (const row of personal.favorites) {
      await api.json("put", `${shared}/favorites/${row.track_id}?profile_id=1`, { starred: false });
    }
    const collections = await api.json<SharedCollections>("get", shared);
    for (const playlist of collections.playlists) {
      await api.json("delete", `${shared}/playlists/${playlist.id}?revision=${playlist.revision}`);
    }
    for (const entry of collections.favorites) {
      await api.json("put", `${shared}/favorites/${entry.track_id}`, { starred: false });
    }
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
