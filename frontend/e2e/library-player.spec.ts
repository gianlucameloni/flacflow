import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryAlbum, LibraryScan, LibraryTrack } from "../src/api/types";
import { orderQueue, queueEntries } from "../src/audio/playQueue";
import { replayGainLevel } from "../src/audio/replayGain";

test.use({ locale: "en-US" });

test("album shuffle groups upcoming discs and preserves the original queue", () => {
  const entries = queueEntries([
    { id: -10, albumId: 1, title: "Current", album: "A", duration: 1, disc: 1, track: 1 },
    { id: -20, albumId: 2, title: "B2", album: "B", duration: 1, disc: 2, track: 1 },
    { id: -31, albumId: 3, title: "C2", album: "C", duration: 1, disc: 1, track: 2 },
    { id: -11, albumId: 1, title: "A2", album: "A", duration: 1, disc: 2, track: 1 },
    { id: -30, albumId: 3, title: "C1", album: "C", duration: 1, disc: 1, track: 1 },
    { id: -21, albumId: 2, title: "B1", album: "B", duration: 1, disc: 1, track: 2 },
  ]);
  const queue = { entries, active: entries[0]!.key };
  const shuffled = orderQueue(queue, "albums");
  expect(shuffled.active).toBe(queue.active);
  expect(shuffled.entries.slice(0, 2).map((entry) => entry.item.title)).toEqual(["Current", "A2"]);
  expect([["B1", "B2", "C1", "C2"], ["C1", "C2", "B1", "B2"]]).toContainEqual(shuffled.entries.slice(2).map((entry) => entry.item.title));
  expect(orderQueue(shuffled, "off")).toEqual(queue);
  const tracks = orderQueue(queue, "tracks");
  expect(tracks.entries[0]).toBe(entries[0]);
  expect(tracks.entries.map((entry) => entry.key).sort()).toEqual(entries.map((entry) => entry.key).sort());
});

test("ReplayGain uses album or track tags with peak protection and supports Opus R128", () => {
  const tags = { replaygain_track_gain: ["+6 dB"], REPLAYGAIN_TRACK_PEAK: ["0.75"], REPLAYGAIN_ALBUM_GAIN: ["-6 dB"] };
  expect(replayGainLevel(tags, "off")).toBe(1);
  expect(replayGainLevel(tags, "track")).toBeCloseTo(1 / 0.75, 5);
  expect(replayGainLevel(tags, "album")).toBeCloseTo(0.501187, 5);
  expect(replayGainLevel({ R128_TRACK_GAIN: ["-2816"] }, "album")).toBeCloseTo(0.501187, 5);
  expect(replayGainLevel({ REPLAYGAIN_TRACK_GAIN: ["not a gain"] }, "track")).toBe(1);
});

test("queue and playlists survive reload with the current Library track paused", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Player test");
  const album = path.join(root, "Night Signals");
  fs.mkdirSync(root, { recursive: true });
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), album, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    const { items: [release] } = await api.json<{ items: LibraryAlbum[] }>("get", "/api/library/albums");
    const { tracks } = await api.json<{ tracks: LibraryTrack[] }>("get", `/api/library/albums/${release!.id}`);
    expect(tracks).toHaveLength(6);
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    const detail = page.getByTestId("library-detail");
    await detail.getByRole("button", { name: "Add to queue", exact: true }).click();
    const title = tracks[1]!.title;
    await detail.getByRole("button", { name: `Play ${title} next`, exact: true }).click();
    await detail.getByTestId("library-back").click();
    const bar = page.getByTestId("player-bar");
    await expect(bar.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Play");
    await bar.getByRole("button", { name: "Now playing" }).click();
    const player = page.getByTestId("player-details");
    const queue = player.getByTestId("player-queue").getByRole("listitem");
    await expect(queue).toHaveCount(7);
    await expect(queue.nth(1)).toContainText(title);
    await expect(queue.nth(2)).toContainText(title);
    await queue.nth(1).getByRole("button", { name: `Move ${title} down` }).click();
    await queue.nth(2).getByRole("button", { name: `Remove ${title}` }).click();
    await expect(queue).toHaveCount(6);
    await queue.nth(1).locator("[draggable=true]").dragTo(queue.nth(4));
    await expect(queue.nth(4)).toContainText(title);
    await expect(queue.first()).toHaveAttribute("aria-current", "true");
    await player.getByRole("button", { name: "Equalizer", exact: true }).click();
    await player.locator("select:visible").first().selectOption("rock");
    const point = player.locator("figure button").first();
    await point.press("ArrowUp");
    await expect(point).toHaveAccessibleName(/4.5 dB/);
    await player.getByRole("button", { name: "Queue", exact: true }).click();
    await player.getByRole("button", { name: "Hide panel" }).click();
    await expect(queue.first()).toBeHidden();
    await player.getByRole("button", { name: "Show panel" }).click();
    await player.getByRole("button", { name: "Close", exact: true }).click();
    const seek = bar.getByTestId("player-seek");
    await seek.fill("1.2");
    const played = await seek.evaluate(input => input.style.getPropertyValue("--played"));
    expect(parseFloat(played)).toBeGreaterThan(0);
    expect(parseFloat(played)).toBeLessThan(100);
    await bar.getByRole("button", { name: "Now playing" }).click();
    await expect(player.locator(".ff-seek")).toHaveCSS("--played", played);
    await player.getByLabel("Playlist name").fill("Late night");
    await player.getByRole("button", { name: "Save playlist in this browser" }).click();
    await expect(player.getByText(/Late night/)).toBeVisible();
    await page.reload();
    await expect(bar.getByTestId("player-title")).toContainText("Opening");
    await expect(bar.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Play");
    await expect(bar.getByTestId("player-seek")).toHaveValue("1.2");
    await expect.poll(() => page.evaluate(() => navigator.mediaSession?.metadata?.title)).toBe("Opening");
    await bar.getByRole("button", { name: "Now playing" }).click();
    await expect(queue).toHaveCount(6);
    await expect(player.getByText(/Late night/)).toBeVisible();
    const replayGain = page.waitForResponse((response) => response.url().endsWith(`/tracks/${tracks[0]!.id}/replaygain`));
    await player.getByLabel("ReplayGain").selectOption("track");
    expect((await replayGain).ok()).toBe(true);
    await player.getByRole("button", { name: "Play Late night", exact: true }).click();
    await expect(player.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("prepares the next Library track before the current one ends", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Player preload");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    const { items: [release] } = await api.json<{ items: LibraryAlbum[] }>("get", "/api/library/albums");
    const { tracks } = await api.json<{ tracks: LibraryTrack[] }>("get", `/api/library/albums/${release!.id}`);
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    const detail = page.getByTestId("library-detail");
    const preload = page.waitForRequest((request) => request.url().endsWith(`/tracks/${tracks[1]!.id}/audio`));
    await detail.getByRole("button", { name: "Play album" }).click();
    await preload;
    await detail.getByTestId("library-back").click();
    await expect(page.getByTestId("player-title")).toContainText(tracks[0]!.title);
    await expect(page.getByTestId("player-title")).toContainText(tracks[1]!.title);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
