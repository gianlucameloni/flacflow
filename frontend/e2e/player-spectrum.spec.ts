import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { LOW_DB, spectrumAnalyzer, spectrumGrid, spectrumWindows } from "../src/audio/spectrum";
import type { AlbumTracks } from "../src/api/types";
import { type Api, expect, test } from "./fixtures";

test("the spectrum subtracts samples before taking a magnitude", () => {
  const grid = { ...spectrumGrid(48000, 4096), width: 1 };
  const dry = Float32Array.from({ length: grid.fftSize }, (_, i) => 0.25 * Math.sin(2 * Math.PI * 80 * i / grid.fftSize));
  const inverse = dry.map((v) => -v);
  const transform = spectrumAnalyzer(grid);
  const [original, equalized, difference] = transform({ columns: 1, original: [dry, inverse], equalized: [inverse, dry] });
  expect(Array.from(equalized)).toEqual(Array.from(original));
  expect(Math.max(...original)).toBeCloseTo(20 * Math.log10(0.25));
  expect(Math.max(...difference)).toBeCloseTo(20 * Math.log10(0.5));
  const identical = transform({ columns: 1, original: [dry], equalized: [dry] });
  expect(identical[2].every((level) => level === LOW_DB)).toBe(true);

  const short = Float32Array.of(1, 2, 3, 4);
  expect(Array.from(spectrumWindows(short, { ...grid, width: 2, fftSize: 4 }, 0, 2, 0))).toEqual([
    0, 1, 2, 3,
    2, 3, 4, 0,
  ]);
});

async function openPlayer(page: Page, api: Api, {
  requestWindow = false, workspace = "Acquisti/HDtracks", playbackRate = 1,
} = {}) {
  await page.addInitScript((rate) => {
    localStorage.setItem("flacflow.lang", "en");
    const gains: GainNode[] = [];
    Object.assign(window, { spectrumGains: gains });
    const nativePlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      this.loop = true;
      this.playbackRate = rate;
      return nativePlay.call(this);
    };
    window.AudioContext = class extends window.AudioContext {
      override createGain() {
        const node = super.createGain();
        gains.push(node);
        return node;
      }
    };
  }, playbackRate);
  await api.openWorkspace(workspace);
  const [album] = await api.albums();
  if (requestWindow) {
    await page.route(`**/api/albums/${album!.id}/tracks`, async (route) => {
      const response = await route.fetch();
      const data: AlbumTracks = await response.json();
      data.tracks = data.tracks.map((track) => ({ ...track, size: 1024 ** 3 }));
      await route.fulfill({ response, json: data });
    });
  }
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("track-play").first().click();
  await expect(page.getByTestId("player-toggle")).toHaveAccessibleName("Pause");
}

test("compare, seek and audition the residual without leaving it active", async ({ api, page }) => {
  await openPlayer(page, api);
  await page.getByTestId("player-eq-open").click();
  const eq = page.getByTestId("player-eq");
  await eq.getByRole("combobox", { name: "Preset", exact: true }).selectOption({ label: "Rock" });
  await eq.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("player-spectrum-open").click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
  await expect(dialog.getByText("Whole track")).toBeVisible();
  await expect(dialog.getByTestId("spectrum-dbfs")).toHaveText("-960 dBFS");
  const plots = await dialog.locator("canvas").evaluateAll((items) => items.map((item) => (item as HTMLCanvasElement).toDataURL()));
  expect(new Set(plots).size).toBe(3);

  const dryGain = () => page.evaluate(() => (window as unknown as { spectrumGains: GainNode[] }).spectrumGains[0]?.gain.value);
  await expect.poll(dryGain).toBeCloseTo(1);
  await dialog.getByTestId("spectrum-listen-difference").click();
  await expect(dialog.getByTestId("spectrum-listen-difference")).toHaveAttribute("aria-pressed", "true");
  await expect.poll(dryGain).toBeLessThan(0);
  await dialog.getByRole("button", { name: "Pause" }).click();
  await dialog.getByTestId("spectrum-plot").first().click();
  expect(Number(await dialog.getByTestId("spectrum-seek").inputValue())).toBeGreaterThan(0);

  const details = dialog.getByTestId("spectrum-difference").getByTestId("spectrum-details");
  await details.focus();
  await expect(dialog.getByRole("tooltip")).toContainText("periodic Hann");
  await expect(dialog.getByRole("tooltip")).toContainText("before the FFT");
  await details.press("Escape");
  await expect(dialog.getByRole("tooltip")).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await details.hover();
  await expect(dialog.getByRole("tooltip")).toBeVisible();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect.poll(dryGain).toBeCloseTo(1);
});

test("large tracks use a bounded audio window and the legacy plot exposes its own settings", async ({ api, page }) => {
  await openPlayer(page, api, { requestWindow: true });
  const window = page.waitForResponse((response) => response.url().includes("window_start=") && response.ok());
  await page.getByTestId("player-spectrum-open").click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  expect((await window).headers()["content-type"]).toBe("audio/wav");
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
  await expect(dialog.getByText(/Audio window/)).toBeVisible();
  await expect(dialog.getByTestId("spectrum-refresh")).toBeVisible();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();

  await page.getByTestId("track-play").first().click({ button: "right" });
  await page.getByRole("menuitem", { name: "Spectrogram…" }).click();
  const source = page.getByTestId("spectrogram-dialog");
  await source.getByTestId("spectrum-details").click();
  await expect(source.getByRole("tooltip")).toContainText("symmetric Hann");
  await expect(source.getByRole("tooltip")).toContainText("-120 to 0 dBFS");
  await expect(source.getByRole("tooltip")).toContainText("linear axis");
});

test("the audio window advances during playback and follows a paused seek", async ({ api, page, state }) => {
  const workspace = "Acquisti/Long spectrum";
  const fixture = path.join(state.source, workspace);
  fs.mkdirSync(fixture, { recursive: true });
  execFileSync("ffmpeg", [
    "-v", "error", "-f", "lavfi", "-i",
    "aevalsrc=0.1*sin(2*PI*if(lt(t\\,24)\\,440\\,1760)*t):sample_rate=96000:duration=160",
    "-ac", "2", "-metadata", "TITLE=Long spectrum", path.join(fixture, "01 - Long spectrum.flac"),
  ]);
  await openPlayer(page, api, { workspace, playbackRate: 3 });
  await page.getByTestId("player-toggle").click();
  await page.getByTestId("player-spectrum-open").click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  const axis = dialog.getByTestId("spectrum-time-axis").locator("span");
  const slider = dialog.getByTestId("spectrum-seek");
  await expect(axis.first()).toHaveText("0:00");
  await expect(axis.last()).toHaveText("0:24");
  const firstCanvas = dialog.getByTestId("spectrum-original").locator("canvas");
  const image = () => firstCanvas.evaluate((canvas) => (canvas as HTMLCanvasElement).toDataURL());
  const initialImage = await image();

  await slider.press("Home");
  await slider.press("PageUp");
  await expect(slider).toHaveValue("16");
  const nextWindow = Promise.withResolvers<void>();
  await page.route((url) => Number(url.searchParams.get("window_start")) > 0, async (route) => {
    await nextWindow.promise;
    await route.continue();
  }, { times: 1 });
  const difference = dialog.getByTestId("spectrum-listen-difference");
  try {
    await difference.click();
    await expect(dialog.getByText("Updating spectrograms…")).toBeVisible();
    await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
    await expect(axis.first()).toHaveText("0:00");
  } finally {
    nextWindow.resolve();
  }
  await expect(axis.first()).toHaveText("0:13");
  await expect.poll(image).not.toBe(initialImage);
  await expect(difference).toHaveAttribute("aria-pressed", "true");
  await expect(dialog.getByTestId("spectrum-plots")).toHaveCSS("--spectrum-cursor", "1");

  await dialog.getByRole("button", { name: "Pause" }).click();
  await slider.press("End");
  await expect(axis.first()).toHaveText("2:18");
  await expect(axis.last()).toHaveText("2:40");
  await expect(dialog.getByTestId("spectrum-plots")).toHaveCSS("--spectrum-position", "100%");

  await slider.press("Home");
  await expect(axis.first()).toHaveText("0:00");
  await expect(axis.last()).toHaveText("0:24");
  await expect(dialog.getByTestId("spectrum-plots")).toHaveCSS("--spectrum-position", "0%");
  await expect(dialog.getByRole("button", { name: "Play", exact: true })).toBeVisible();
});
