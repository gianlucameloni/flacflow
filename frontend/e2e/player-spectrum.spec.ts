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

async function openPlayer(page: Page, api: Api, requestWindow = false) {
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.lang", "en");
    const gains: GainNode[] = [];
    Object.assign(window, { spectrumGains: gains });
    const nativePlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      this.loop = true;
      return nativePlay.call(this);
    };
    window.AudioContext = class extends window.AudioContext {
      override createGain() {
        const node = super.createGain();
        gains.push(node);
        return node;
      }
    };
  });
  await api.openWorkspace("Acquisti/HDtracks");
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
  await openPlayer(page, api, true);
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
