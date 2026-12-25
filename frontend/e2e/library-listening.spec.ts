import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan, ListeningDashboard } from "../src/api/types";

test.use({ locale: "en-US" });
const history = "/api/library/listening";

test("shared history measures actual browser playback, excludes seeks and respects local privacy", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Listening");
  fs.mkdirSync(root);
  const album = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals");
  const source = fs.readdirSync(album).find((filename) => filename.includes("Opening") && filename.endsWith(".flac"));
  expect(source).toBeTruthy();
  execFileSync("ffmpeg", [
    "-v", "error", "-i", path.join(album, source!), "-af", "apad=pad_dur=15", "-c:a", "flac", path.join(root, "01.flac"),
  ], { timeout: 15_000 });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  const read = () => api.json<ListeningDashboard>("get", history);
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const open = page.getByRole("button", { name: "Listening history", exact: true });
    const panel = page.getByRole("dialog", { name: "Listening history", exact: true });
    await open.click();
    await expect(panel.getByText("Listening history is off.")).toBeVisible();
    await panel.getByRole("button", { name: "Enable listening history…" }).press("Enter");
    await expect(panel.getByLabel("Save listening history on this server")).not.toBeChecked();
    await panel.getByLabel("Save listening history on this server").click();
    await expect(panel.getByLabel("Save listening history on this server")).toBeChecked();
    await panel.getByRole("group", { name: "Listening history" }).getByRole("button", { name: "Listening statistics", exact: true }).click();
    await expect(panel.getByRole("button", { name: "Enable listening history…" })).toHaveCount(0);
    await panel.getByRole("button", { name: "Close", exact: true }).click();

    await page.getByTestId("library-album").click();
    const library = page.getByTestId("library-detail");
    await library.getByRole("button", { name: "Play album", exact: true }).click();
    await library.getByTestId("library-back").click();
    const player = page.getByTestId("player-bar");
    await expect(player.getByTestId("player-time")).not.toHaveText("0:00");
    const seek = player.getByTestId("player-seek");
    await seek.fill("10");
    await expect(player.getByTestId("player-time")).toHaveText("0:10");
    await player.getByRole("button", { name: "Pause", exact: true }).click();
    await expect.poll(async () => (await read()).plays).toBe(1);
    const before = await read();
    expect(before.seconds).toBeGreaterThan(0.25);
    expect(before.seconds).toBeLessThan(3);
    expect(before.history[0]!.coverage).toBeLessThan(0.4);

    await open.click();
    await panel.getByRole("button", { name: "Recent plays", exact: true }).click();
    await expect(panel.getByText("Opening", { exact: true })).toBeVisible();
    await expect(panel.getByText("FlacFlow", { exact: true })).toBeVisible();
    await expect(panel.getByText(/Subsonic clients report/)).toHaveCount(0);
    await panel.getByRole("group", { name: "Listening history" }).getByRole("button", { name: "Listening privacy", exact: true }).click();
    await panel.getByLabel("Exclude this browser from listening history").check();
    await panel.getByRole("button", { name: "Close", exact: true }).click();
    const atExclusion = await read();
    let reports = 0;
    page.on("request", req => { if (req.url().endsWith(history + "/report")) reports++; });
    await player.getByRole("button", { name: "Play", exact: true }).click();
    await expect(player.getByTestId("player-time")).toHaveText("0:11");
    await player.getByRole("button", { name: "Pause", exact: true }).click();
    expect(reports).toBe(0);
    expect((await read()).seconds).toBe(atExclusion.seconds);

    await open.click();
    await panel.getByRole("button", { name: "Recent plays", exact: true }).click();
    await panel.getByRole("button", { name: "Remove listening entry for Opening" }).click();
    await page.getByRole("dialog", { name: "Remove this play from listening history?" }).getByRole("button", { name: "Remove" }).click();
    await expect(panel.getByText("No listening data here yet.")).toBeVisible();
    expect((await read()).history).toHaveLength(0);
  } finally {
    await api.json("put", `${history}/options`, { enabled: false, retention_days: 90 });
    await api.json("delete", history);
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("switching listeners mid-track keeps the original history and respects private listening", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Listener switch");
  fs.mkdirSync(root);
  const album = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals");
  const source = fs.readdirSync(album).find((file) => file.includes("Opening") && file.endsWith(".flac"));
  execFileSync("ffmpeg", ["-v", "error", "-i", path.join(album, source!), "-af", "apad=pad_dur=30",
    "-c:a", "flac", path.join(root, "01.flac")], { timeout: 15_000 });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  const profiles = "/api/library/listeners";
  const { id } = await api.json<{ id: number }>("post", profiles, { name: "Kitchen" });
  const read = () => api.json<ListeningDashboard>("get", history + "?profile_id=" + id);
  try {
    await api.json("put", history + "/options?profile_id=" + id, { enabled: true, retention_days: 0 });
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByRole("combobox", { name: "Listening profile", exact: true }).selectOption(String(id));
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Play album", exact: true }).click();
    const bar = page.getByTestId("player-bar");
    await expect(bar.getByTestId("player-time")).not.toHaveText("0:00");
    const details = page.getByTestId("player-details");
    await bar.getByRole("button", { name: "Now playing" }).click();
    await details.getByRole("combobox", { name: "Profile for the next track" }).selectOption("1");
    await expect(details.getByText("Current track · Kitchen")).toBeVisible();
    await page.keyboard.press("Escape");
    await bar.getByRole("button", { name: "Pause", exact: true }).click();
    await expect.poll(async () => (await read()).plays).toBe(1);
    const before = (await read()).seconds;
    await bar.getByRole("button", { name: "Now playing" }).click();
    await details.getByLabel("Private listening in this tab").check();
    await page.keyboard.press("Escape");
    const time = await bar.getByTestId("player-time").innerText();
    await bar.getByRole("button", { name: "Play", exact: true }).click();
    await expect(bar.getByTestId("player-time")).not.toHaveText(time);
    await bar.getByRole("button", { name: "Pause", exact: true }).click();
    expect((await read()).seconds).toBe(before);
    expect((await api.json<ListeningDashboard>("get", history)).plays).toBe(0);
  } finally {
    const item = profiles + "/" + id;
    await api.json("delete", item, await api.json("get", item));
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});
