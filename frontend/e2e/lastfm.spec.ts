import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LastfmState, LibraryScan, ListeningOptions } from "../src/api/types";

test.use({ locale: "en-US" });

test("save a key, authorize in the browser and turn scrobbling on", async ({ page }) => {
  let state: LastfmState = { api_key: "none", secret: "none", user: null, enabled: false, suggestions: false, error: null, pending: 0 };
  let approved = false;
  // The test must never contact Last.fm.
  await page.route("**/api/lastfm**", (route) => route.fulfill({ json: state }));
  await page.route("**/api/lastfm/credentials", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ api_key: "key123", secret: "secret123" });
    state = { ...state, api_key: "setting", secret: "setting" };
    await route.fulfill({ json: state });
  });
  await page.route("**/api/lastfm/connect", (route) => route.fulfill({ json: { url: "https://www.last.fm/api/auth/?token=t" } }));
  await page.route("**/api/lastfm/complete", async (route) => {
    if (!approved) return route.fulfill({ status: 400, json: { detail: { code: "lastfm.unauthorized", params: {} } } });
    state = { ...state, user: "listener" };
    await route.fulfill({ json: state });
  });
  await page.route("**/api/lastfm/enabled", async (route) => {
    state = { ...state, enabled: route.request().postDataJSON().enabled, pending: 2 };
    await route.fulfill({ json: state });
  });
  await page.route("**/api/lastfm/suggestions", async (route) => {
    state = { ...state, suggestions: route.request().postDataJSON().enabled };
    await route.fulfill({ json: state });
  });
  await page.goto("/#/settings?tab=library&section=lastfm");
  const card = page.getByTestId("lastfm-settings");
  const complete = card.getByLabel("Complete similar albums and artists with Last.fm");
  await expect(complete).toHaveCount(0);
  await expect(card.getByText(/original listening profile.*Library.*web or desktop player/)).toBeVisible();
  await expect(card.getByText(/Subsonic plays.*never sends them to Last.fm/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Connect Last.fm" })).toBeDisabled();
  await card.getByLabel("API key").fill("key123");
  await card.getByLabel("Shared secret").fill("secret123");
  await card.getByRole("button", { name: "Save key" }).click();
  await expect(card.getByLabel("Shared secret")).toHaveValue("");
  await expect(complete).not.toBeChecked();
  await complete.click();
  await expect(complete).toBeChecked();
  await card.getByRole("button", { name: "Connect Last.fm" }).click();
  await expect(card.getByRole("link", { name: "Open Last.fm to allow access" })).toHaveAttribute("href", /last\.fm\/api\/auth/);
  await card.getByRole("button", { name: "Complete connection" }).click();
  await expect(card.getByText("Allow access on Last.fm, then complete the connection.")).toBeVisible();
  approved = true;
  await card.getByRole("button", { name: "Complete connection" }).click();
  await expect(card.getByText("Connected as listener")).toBeVisible();
  const send = card.getByLabel("Send plays to Last.fm");
  await expect(send).not.toBeChecked();
  await send.click();
  await expect(send).toBeChecked();
  await expect(card.getByText("2 plays waiting to be sent")).toBeVisible();
});

test("scrobbling measures playback while shared history is off", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Scrobble");
  fs.mkdirSync(root);
  const album = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals");
  const source = fs.readdirSync(album).find((filename) => filename.includes("Opening") && filename.endsWith(".flac"));
  execFileSync("ffmpeg", [
    "-v", "error", "-i", path.join(album, source!), "-af", "apad=pad_dur=15", "-c:a", "flac", path.join(root, "01.flac"),
  ], { timeout: 15_000 });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    const options = await api.json<ListeningOptions>("get", "/api/library/listening/options");
    expect(options).toMatchObject({ enabled: false, scrobbling: false });
    await page.route("**/api/library/listening/options?profile_id=1", (route) => route.fulfill({ json: { ...options, scrobbling: true } }));
    const reported = page.waitForRequest((request) => request.url().endsWith("/api/library/listening/report"));
    const announced = page.waitForRequest((request) => request.url().endsWith("/api/library/listening/now-playing"));
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Play album", exact: true }).click();
    const player = page.getByTestId("player-bar");
    const current = (await announced).postDataJSON();
    await player.getByRole("button", { name: "Pause", exact: true }).click();
    const report = (await reported).postDataJSON();
    expect(report.seconds).toBeGreaterThan(3);
    expect(current).toEqual({ track_id: report.track_id, generation: report.generation });
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
