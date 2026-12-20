import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });

test("consecutive FLAC sources share an exact audio boundary and stop on pause", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Continuous");
  fs.mkdirSync(root);
  for (let i = 1; i <= 3; i++) {
    execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000:duration=3",
      "-ac", "2", "-metadata", "album=Continuous", "-metadata", "artist=Test", "-metadata", "track=" + i,
      "-metadata", "title=Part " + i, "-c:a", "flac", path.join(root, i + ".flac")]);
  }
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.addInitScript(() => {
      const start = AudioBufferSourceNode.prototype.start;
      AudioBufferSourceNode.prototype.start = function (when = 0, offset = 0, duration) {
        if (this.buffer && this.context instanceof AudioContext) {
          const times = JSON.parse(sessionStorage.getItem("test.timeline") ?? "[]");
          times.push({ start: when, end: when + this.buffer.duration - offset });
          sessionStorage.setItem("test.timeline", JSON.stringify(times));
        }
        start.call(this, when, offset, duration);
      };
    });
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Play album", exact: true }).click();
    const timeline = () => page.evaluate(() => JSON.parse(sessionStorage.getItem("test.timeline") ?? "[]"));
    await expect.poll(async () => (await timeline()).length).toBeGreaterThanOrEqual(2);
    const times = await timeline();
    expect(times[1].start).toBe(times[0].end);
    const bar = page.getByTestId("player-bar");
    await bar.getByTestId("player-toggle").click();
    await bar.getByTestId("player-seek").fill("1.2");
    await expect(bar.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Play");
    await bar.getByTestId("player-toggle").click();
    await expect(bar.getByTestId("player-title")).toContainText("Part 2");
    await expect(bar.getByTestId("player-title")).toContainText("Part 3");
    const resumed = await timeline();
    expect(resumed.at(-1).start).toBe(resumed.at(-2).end);
    await page.goto("/#/settings?tab=system&section=equalizer");
    const option = page.getByLabel("Gapless playback", { exact: true });
    await option.uncheck();
    await page.reload();
    await expect(option).not.toBeChecked();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("failed FLAC buffer decoding falls back to native playback without losing the queue", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Native fallback");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.addInitScript(() => {
      AudioContext.prototype.decodeAudioData = async () => {
        sessionStorage.setItem("test.decode", "failed");
        throw new Error("Decoder unavailable");
      };
    });
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Play album", exact: true }).click();
    const bar = page.getByTestId("player-bar");
    await expect(bar.getByTestId("player-title")).toContainText("Opening");
    await expect(bar.getByTestId("player-time")).toHaveText("0:01");
    expect(await page.evaluate(() => sessionStorage.getItem("test.decode"))).toBe("failed");
    await expect(bar.getByTestId("player-title")).toContainText("Harbor Lights");
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
