import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import { lyricsSource, parseLrc } from "../src/audio/lyrics";

test.use({ locale: "en-US" });

test("LRC handles repeated timestamps and offsets, and preview IDs use their workspace source", () => {
  expect(parseLrc("\uFEFF[ar:Test artist]\r\n[offset:+250]\n[00:02.50][00:01.00]First line\n[00:01.00]Second line\n[0:03.025]<00:03.025>Third line\n[00:04]")).toEqual([
    { time: 0.75, text: "First line\nSecond line" },
    { time: 2.25, text: "First line" },
    { time: 2.775, text: "Third line" },
    { time: 3.75, text: "" },
  ]);
  const track = { title: "Test", album: "Album", duration: 3 };
  expect(lyricsSource({ ...track, id: 8 })).toEqual({ type: "workspace", id: 8 });
  expect(lyricsSource({ ...track, id: -8, audioUrl: "api/library/tracks/8/audio" })).toEqual({ type: "library", id: 8 });
  expect(lyricsSource({ ...track, id: -8, audioUrl: "api/export/preview/example", sourceTrackId: 7 })).toEqual({ type: "workspace", id: 7 });
});

test("workspace player follows timed lyrics, seeks to a line, and switches to plain or absent lyrics", async ({ api, page }) => {
  await page.addInitScript(() => {
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      this.loop = true;
      return play.call(this);
    };
  });
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", { items: [
    { track_id: tracks[0]!.id, ops: [{ op: "set", key: "SYNCEDLYRICS", values: [
      "[00:00.00]First timed line\n[00:01.20]Second timed line\n[00:01.80]Third timed line",
    ] }] },
    { track_id: tracks[1]!.id, ops: [{ op: "set", key: "LYRICS", values: ["Only plain text\nAnother line"] }] },
  ] });
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("track-play").first().click();
  const play = page.getByTestId("player-toggle");
  await expect(play).toHaveAccessibleName("Pause");
  await play.click();
  const lyrics = page.getByTestId("player-lyrics");
  const open = page.getByTestId("player-lyrics-open");
  await open.click();
  await expect(lyrics.getByRole("checkbox", { name: "Follow playback" })).toBeChecked();
  const line = lyrics.getByRole("button", { name: /Second timed line/ });
  await line.click();
  await expect(lyrics.locator('[aria-current="true"]')).toContainText("Second timed line");
  await expect(page.getByTestId("player-seek")).toHaveValue("1.2");
  await expect(play).toHaveAccessibleName("Play");
  await play.click();
  await expect(lyrics.locator('[aria-current="true"]')).toContainText("Third timed line");

  const next = page.getByTestId("player-next");
  await next.click();
  await expect(lyrics).toContainText("Only plain text");
  await expect(lyrics.getByRole("checkbox")).toHaveCount(0);
  await next.click();
  await expect(lyrics).toContainText("No lyrics for this track.");
  await lyrics.getByRole("button", { name: "Close", exact: true }).focus();
  await page.keyboard.press("Escape");
  await expect(lyrics).toHaveCount(0);
  await expect(open).toBeFocused();
});

test("library sidecar lyrics switch to workspace tags without closing the lyrics panel", async ({ api, page, state }) => {
  const purchase = "Acquisti/HDtracks/Aria Nova - Spectrum";
  const destination = path.join(state.exportFlac, "Library album");
  fs.cpSync(path.join(state.source, purchase), destination, { recursive: true });
  for (const file of fs.readdirSync(destination).filter((name) => name.endsWith(".flac"))) {
    fs.writeFileSync(path.join(destination, file.replace(/\.flac$/, ".lrc")), "[00:00.00]Library sidecar line");
  }
  const folder = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: state.exportFlac });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    const detail = page.getByTestId("library-detail");
    await detail.getByRole("button", { name: "Play album" }).click();
    await detail.getByRole("button", { name: "Close", exact: true }).last().click();
    await page.getByTestId("player-lyrics-open").click();
    const lyrics = page.getByTestId("player-lyrics");
    await expect(lyrics).toContainText("Library sidecar line");

    await api.openWorkspace(purchase);
    const [album] = await api.albums();
    const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
    await api.json("post", "/api/tracks/edit", { items: [{ track_id: tracks[0]!.id, ops: [
      { op: "set", key: "LYRICS", values: ["Workspace edits appear here"] },
    ] }] });
    await page.evaluate((id) => { window.location.hash = `/album/${id}`; }, album!.id);
    await page.getByTestId("track-play").first().click();
    await expect(lyrics).toContainText("Workspace edits appear here");
    await expect(lyrics).not.toContainText("Library sidecar line");
  } finally {
    await api.json("delete", `/api/library/folders/${folder.folder_id}`);
  }
});
