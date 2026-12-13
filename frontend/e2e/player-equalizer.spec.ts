import { type Api, expect, test } from "./fixtures";
import type { Page } from "@playwright/test";

async function openPlayer(page: Page, api: Api) {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("track-play").first().click();
  await expect(page.getByTestId("player-toggle")).toHaveAccessibleName("Pause");
  await page.getByTestId("player-eq-open").click();
  return page.getByTestId("player-eq");
}

test("equalizer switches without restarting the track and remembers custom presets", async ({ page, api }) => {
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.lang", "en");
    const monitor = { playCount: 0, filters: [] as BiquadFilterNode[], gains: [] as GainNode[] };
    Object.assign(window, { eqMonitor: monitor });
    const nativePlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      monitor.playCount++;
      this.loop = true;
      return nativePlay.call(this);
    };
    window.AudioContext = class extends window.AudioContext {
      override createBiquadFilter() {
        const node = super.createBiquadFilter();
        monitor.filters.push(node);
        return node;
      }
      override createGain() {
        const node = super.createGain();
        monitor.gains.push(node);
        return node;
      }
    };
  });

  const dialog = await openPlayer(page, api);
  const enabled = dialog.getByRole("checkbox", { name: "Enable equalizer" });
  const preset = dialog.getByRole("combobox", { name: "Preset", exact: true });
  const bands = dialog.getByTestId("eq-band");
  const expectMix = (dry: number, wet: number) => expect.poll(() => page.evaluate(() => {
    const { gains, playCount } = (window as unknown as { eqMonitor: { gains: GainNode[]; playCount: number } }).eqMonitor;
    return {
      dry: Math.round((gains[0]?.gain.value ?? -1) * 100),
      wet: Math.round((gains[1]?.gain.value ?? -1) * 100),
      playCount,
    };
  })).toEqual({ dry, wet, playCount: 1 });

  await expect(enabled).not.toBeChecked();
  await expectMix(100, 0);
  await preset.selectOption({ label: "Rock" });
  await expect(bands).toHaveCount(3);
  await enabled.check();
  await expectMix(0, 100);
  await dialog.getByRole("button", { name: "Add band" }).click();
  const added = bands.last();
  const hz = added.getByRole("spinbutton", { name: "Frequency (Hz)" });
  await hz.fill("1800");
  await hz.press("Tab");
  const gain = added.getByRole("spinbutton", { name: "Gain (dB)" });
  await gain.fill("-6");
  await gain.press("Tab");
  await expect.poll(() => page.evaluate(() => {
    const { filters } = (window as unknown as { eqMonitor: { filters: BiquadFilterNode[] } }).eqMonitor;
    return [Math.round(filters[3]!.frequency.value), Math.round(filters[3]!.gain.value)];
  })).toEqual([1800, -6]);
  await enabled.uncheck();
  await expectMix(100, 0);

  await dialog.getByLabel("Preset name").fill("My headphones");
  await dialog.getByRole("button", { name: "Save preset" }).click();
  await expect(dialog.getByRole("button", { name: "Delete preset" })).toBeVisible();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByTestId("player-toggle")).toHaveAccessibleName("Pause");

  await page.reload();
  await page.getByTestId("track-play").first().click();
  await page.getByTestId("player-eq-open").click();
  await preset.selectOption({ label: "My headphones" });
  await expect(bands).toHaveCount(4);
  await expect(bands.last().getByRole("spinbutton", { name: "Frequency (Hz)" })).toHaveValue("1800");
  await expect(bands.last().getByRole("spinbutton", { name: "Gain (dB)" })).toHaveValue("-6");
  await expect(enabled).not.toBeChecked();
  await dialog.getByRole("button", { name: "Delete preset" }).click();
  await expect(preset.locator("option", { hasText: "My headphones" })).toHaveCount(0);
});

test("native playback is available when Web Audio cannot initialize", async ({ page, api }) => {
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.lang", "en");
    Object.defineProperty(window, "AudioContext", { value: undefined });
  });

  const dialog = await openPlayer(page, api);
  await expect(dialog.getByRole("checkbox", { name: "Enable equalizer" })).toBeDisabled();
  await expect(dialog.getByRole("status")).toContainText("Playback is still available.");
});
