import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { LOW_DB, spectrumAnalyzer, spectrumGrid, spectrumWindows } from "../src/audio/spectrum";
import { displayScale, meanPath, pixel, variation } from "../src/audio/spectrumDisplay";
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
  requestWindow = false, workspace = "Acquisti/HDtracks", playbackRate = 1, loop = true,
} = {}) {
  await page.addInitScript(({ rate, loop }) => {
    localStorage.setItem("flacflow.lang", "en");
    const gains: GainNode[] = [];
    Object.assign(window, { spectrumGains: gains });
    const nativePlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      this.loop = loop;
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
  }, { rate: playbackRate, loop });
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

test("A/B setup keeps playback running and captures the playhead only on request", async ({ api, page }) => {
  await openPlayer(page, api, { playbackRate: 0.5 });
  await page.getByTestId("player-eq-open").click();
  const dialog = page.getByTestId("player-eq");
  const seek = dialog.getByTestId("analysis-seek");
  const compare = dialog.getByTestId("audio-comparison");
  const start = compare.getByLabel("Start (seconds)");
  const requests: string[] = [];
  page.on("request", r => { if (r.url().includes("window_length=")) requests.push(r.url()); });
  await dialog.getByRole("tab", { name: "A/B & ABX" }).click();
  const captured = await start.inputValue();
  const time = await seek.inputValue();
  await expect.poll(() => seek.inputValue()).not.toBe(time);
  await expect(start).toHaveValue(captured);
  await dialog.getByRole("button", { name: "Pause", exact: true }).click();
  await seek.fill("1");
  await expect(start).toHaveValue(captured);
  await compare.getByRole("button", { name: "Use current position" }).click();
  await expect(start).toHaveValue("1");
  await compare.getByLabel("Length (seconds)").fill("0.5");
  await compare.getByRole("button", { name: "Next passage" }).click();
  await expect(start).toHaveValue("1.5");
  await compare.getByLabel("Level matching").selectOption("rms");
  await expect(compare.getByTestId("comparison-levels")).toHaveCount(0);
  expect(requests).toEqual([]);
  await compare.getByRole("button", { name: "Start A/B loop" }).click();
  await compare.getByRole("button", { name: "Pause loop" }).click();
  await compare.getByRole("button", { name: "Stop loop" }).click();
  await expect(dialog.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await expect(seek).toHaveValue("1");
});

async function enableRockEq(page: Page) {
  await page.getByTestId("player-eq-open").click();
  const eq = page.getByTestId("player-eq");
  await eq.getByRole("combobox", { name: "Preset", exact: true }).selectOption({ label: "Rock" });
  await eq.getByRole("checkbox", { name: "Enable equalizer" }).check();
  await eq.getByRole("button", { name: "Close", exact: true }).click();
  return eq;
}

test("compare and audition the signals with EQ on, then bypass and restore the same preset", async ({ api, page }) => {
  await openPlayer(page, api);
  const eq = await enableRockEq(page);
  const enabled = eq.getByRole("checkbox", { name: "Enable equalizer" });
  const openSpectrum = page.getByTestId("player-spectrum-open");
  await openSpectrum.click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  const closeSpectrum = dialog.getByRole("button", { name: "Close", exact: true });
  const original = dialog.getByTestId("spectrum-listen-original");
  const equalized = dialog.getByTestId("spectrum-listen-equalized");
  const difference = dialog.getByTestId("spectrum-listen-difference");
  const canvases = () => dialog.locator("canvas").evaluateAll((items) =>
    items.map((item) => (item as HTMLCanvasElement).toDataURL()));
  const mix = () => page.evaluate(() => (window as unknown as { spectrumGains: GainNode[] }).spectrumGains
    .slice(0, 2).map((node) => Math.round(node.gain.value * 100)));
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
  await expect(dialog.getByText("Whole track")).toBeVisible();
  await expect(dialog.getByTestId("spectrum-dbfs")).toHaveText("-960 dBFS");
  const plots = await canvases();
  expect(new Set(plots).size).toBe(3);

  await expect(equalized).toHaveAttribute("aria-pressed", "true");
  await expect.poll(mix).toEqual([0, 100]);
  await original.click();
  await expect.poll(mix).toEqual([100, 0]);
  await difference.click();
  await expect(difference).toHaveAttribute("aria-pressed", "true");
  await expect.poll(async () => (await mix())[0]).toBeLessThan(0);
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
  await closeSpectrum.click();
  await expect.poll(mix).toEqual([0, 100]);

  const openEq = page.getByTestId("player-eq-open");
  const preset = eq.getByRole("combobox", { name: "Preset", exact: true });
  const closeEq = eq.getByRole("button", { name: "Close", exact: true });
  await openEq.click();
  await enabled.uncheck();
  await expect(preset).toHaveValue("rock");
  await closeEq.click();
  await openSpectrum.click();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(1);
  await expect(dialog.getByRole("status")).toContainText("Equalizer off");
  await expect(original).toHaveAttribute("aria-pressed", "true");
  await expect(equalized).toBeDisabled();
  await expect(difference).toBeDisabled();
  await expect.poll(mix).toEqual([100, 0]);
  expect(await canvases()).toEqual([plots[0]]);

  await dialog.getByRole("button", { name: "Enable EQ", exact: true }).click();
  await expect(enabled).not.toBeChecked();
  await expect(preset).toHaveValue("rock");
  await enabled.check();
  await expect(enabled).toBeChecked();
  await eq.getByRole("tab", { name: "Spectrogram" }).click();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
  await expect(equalized).toBeEnabled();
  await expect(difference).toBeEnabled();
  await expect(equalized).toHaveAttribute("aria-pressed", "true");
  await expect.poll(mix).toEqual([0, 100]);
  await expect.poll(canvases).toEqual(plots);
});

test("large tracks use a bounded audio window and the legacy plot exposes its own settings", async ({ api, page }) => {
  await openPlayer(page, api, { requestWindow: true });
  const window = page.waitForResponse((response) => response.url().includes("window_start=") && response.ok());
  await page.getByTestId("player-spectrum-open").click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  expect((await window).headers()["content-type"]).toBe("audio/wav");
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(1);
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
  try {
    execFileSync("ffmpeg", [
      "-v", "error", "-f", "lavfi", "-i",
      "aevalsrc=0.1*sin(2*PI*if(lt(t\\,24)\\,440\\,1760)*t):sample_rate=96000:duration=160",
      "-ac", "2", "-metadata", "TITLE=Long spectrum", path.join(fixture, "01 - Long spectrum.flac"),
    ]);
    await openPlayer(page, api, { workspace, playbackRate: 3, loop: false });
    await page.getByTestId("player-toggle").click();
    await enableRockEq(page);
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
  } finally {
    await api.closeWorkspace();
    fs.rmSync(fixture, { recursive: true, force: true });
  }
});

test("a restored Library track shows its spectrum before the first Play", async ({ api, page, state }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  const root = path.join(state.exportFlac, "Paused spectrum");
  fs.mkdirSync(root);
  execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=duration=133:sample_rate=44100",
    "-metadata", "album=Probe", path.join(root, "probe.mp3")]);
  const scan = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Add to queue", exact: true }).click();
    await expect(page.getByTestId("player-title")).toContainText("probe");
    await page.reload();
    await page.getByTestId("player-title").click();
    await page.getByTestId("player-details").getByRole("button", { name: "Spectrogram", exact: true }).click();
    const dialog = page.getByTestId("player-spectrum-dialog");
    await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(1);
    await expect(dialog.getByRole("button", { name: "Play", exact: true })).toBeVisible();
    await expect(dialog).toContainText("0:00 / 2:13");
    await dialog.getByRole("tab", { name: "Equalizer" }).click();
    const editor = page.getByTestId("player-eq");
    await editor.getByRole("combobox", { name: "Preset", exact: true }).selectOption("rock");
    await editor.getByRole("tab", { name: "A/B & ABX" }).click();
    await expect(editor.getByTestId("audio-comparison")).toContainText("Rock");
    await editor.getByRole("button", { name: "Start A/B loop" }).click();
    await expect(editor.getByTestId("comparison-levels")).toContainText("Rock");
    await editor.getByRole("button", { name: "Edit EQ" }).click();
    await expect(editor.getByRole("button", { name: "Play", exact: true })).toBeVisible();
    await expect(editor.getByRole("checkbox", { name: "Enable equalizer" })).not.toBeChecked();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("EQ display isolates filters and preserves the actual residual and transport", async ({api,page}) => {
  await openPlayer(page, api);
  await enableRockEq(page);
  const open = page.getByTestId("player-spectrum-open");
  await open.click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  const mode = (name:string) => dialog.getByRole("radio", {name, exact:true});
  const plot = dialog.getByTestId("spectrum-plot").first();
  const images = () => dialog.locator("canvas").evaluateAll(items => items.map(c => (c as HTMLCanvasElement).toDataURL()));
  await expect(mode("EQ comparison")).toBeChecked();
  await dialog.getByRole("button",{name:"Pause"}).click();
  const seek = dialog.getByTestId("spectrum-seek");
  await expect(dialog.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await seek.press("Home");
  await expect(seek).toHaveValue("0");
  const time = await seek.inputValue();
  const compensated = await images();
  await dialog.getByRole("checkbox",{name:/Exclude preamp/}).uncheck();
  const actual = await images();
  expect(actual[0]).toBe(compensated[0]);
  expect(actual[1]).not.toBe(compensated[1]);
  expect(actual[2]).not.toBe(compensated[2]);
  await mode("EQ comparison").press("ArrowLeft");
  await expect(mode("Contrast")).toBeChecked();
  const contrast = await images();
  await mode("Absolute").check();
  const absolute = await images();
  expect(absolute[0]).toBe(actual[0]);
  for (const i of [0,1,2]) expect(contrast[i]).not.toBe(absolute[i]);
  await plot.press("ArrowRight");
  await expect(dialog.getByTestId("spectrum-reading")).toContainText("Filters");
  await dialog.getByRole("combobox",{name:"Time zoom"}).selectOption("4");
  await expect(dialog.getByRole("slider",{name:"Start of visible section"})).toBeVisible();
  await expect(seek).toHaveValue(time);
  await expect(dialog.getByTestId("spectrum-listen-equalized")).toHaveAttribute("aria-pressed","true");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await open.click();
  await expect(mode("Absolute")).toBeChecked();
});

test("EQ display preserves silence, sign and levels beyond the color range", () => {
  const grid = { ...spectrumGrid(48000, 4096), height: 1 };
  const dry = Float32Array.of(LOW_DB, -12, -12, -12);
  const wet = Float32Array.of(LOW_DB, -18, 6, -48);
  const scale = displayScale(grid, dry, "compare", -6);
  expect(variation(-12, -18, -6)).toBe(0);
  expect(variation(-12, 6, 0)).toBe(18);
  expect(variation(-12, -48, 0)).toBe(-36);
  expect(variation(-81, -75, 0)).toBeNull();
  expect(variation(-50, LOW_DB, 0)).toBeNull();
  const color = (pane:number, column:number) => pixel([dry,wet,dry],pane,column,scale);
  expect(color(1,0)).toEqual(color(0,0));
  expect(color(2,0)).toEqual(color(0,0));
  expect(color(1,1)).toEqual(color(0,1));
  expect(color(2,2)[0]).toBeGreaterThan(color(2,2)[2]!);
  expect(color(2,3)[2]).toBeGreaterThan(color(2,3)[0]!);
  expect(meanPath(dry,1,0,2,0)).toBe("M0 15.01");
});

test("time zoom starts at playback and leaves manual panning and paused inspection alone", async ({ api, page }) => {
  await openPlayer(page, api, { playbackRate: 0.25 });
  await page.getByTestId("player-spectrum-open").click();
  const dialog = page.getByTestId("player-spectrum-dialog");
  const zoom = dialog.getByRole("combobox", { name: "Time zoom" });
  const pan = dialog.getByRole("slider", { name: "Start of visible section" });
  const seek = dialog.getByTestId("spectrum-seek");
  const plot = dialog.getByTestId("spectrum-plot").first();
  await plot.press("ArrowRight");
  await seek.fill("0.4");
  const position = () => dialog.getByTestId("spectrum-plots").evaluate(el =>
    parseFloat(el.style.getPropertyValue("--spectrum-position")) / 100);
  await expect.poll(position).toBeGreaterThan(0.1);
  const before = await position();
  await zoom.selectOption("8");
  const after = await position();
  const first = Number(await pan.inputValue()) / Number(await pan.getAttribute("max")) * 7 / 8;
  expect(first).toBeGreaterThanOrEqual(before - 0.02);
  expect(first).toBeLessThanOrEqual(after + 0.02);
  await pan.press("Home");
  await expect.poll(position).toBeGreaterThan(after);
  await expect(pan).toHaveValue("0");
  await dialog.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await zoom.selectOption("4");
  await expect(pan).toHaveValue("0");
  await seek.fill(String(0.6 * Number(await seek.getAttribute("max"))));
  await dialog.getByRole("button", { name: "Play", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  await expect.poll(position).toBeGreaterThan(0.5);
  await zoom.selectOption("2");
  await expect(pan).toHaveValue((await pan.getAttribute("max"))!);
  await zoom.selectOption("1");
  await expect(pan).toBeHidden();
});
