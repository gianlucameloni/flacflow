import { readFile } from "node:fs/promises";
import { expect, test } from "./fixtures";
import type { PresetCollection } from "../src/hooks/useEqPresets";

test.use({ locale: "en-US" });
const file = (name: string, text: string) => ({ name, buffer: Buffer.from(text), mimeType: "text/plain" });
const txt = "Preamp: -4 dB\nFilter 1: ON PK Fc 100 Hz Gain 2 dB Q 1.5";

test("review a shelf, transfer a preset and avoid overwriting the collection", async ({ api, page }) => {
  const url = "/api/settings/eq-presets";
  const initial = await api.json<PresetCollection>("get", url);
  const download = async (name: string) => {
    const event = page.waitForEvent("download");
    await page.getByRole("button", { name, exact: true }).click();
    return readFile(await (await event).path(), "utf8");
  };
  try {
    await page.goto("/#/settings?tab=system&section=equalizer");
    const input = page.getByTestId("section-equalizer").getByTestId("eq-file");
    await input.setInputFiles(file("bad.txt", txt + "\nGraphicEQ: 20 1"));
    await expect(page.getByText(/Line 3/)).toBeVisible();
    await input.setInputFiles(file("Studio.txt", txt + "\nFilter 2: ON LSC Fc 80 Hz Gain 3 dB Q 1.2"));
    const preview = page.getByTestId("eq-import");
    const save = preview.getByRole("button", { name: /Save to settings/ });
    await expect(save).toBeDisabled();
    await expect(preview.getByRole("img")).toBeVisible();
    await preview.getByRole("checkbox").check();
    await save.click();
    await expect(preview).toHaveCount(0);
    const collection = await download("Download all presets · JSON");
    expect(JSON.parse(collection).kind).toBe("collection");
    await input.setInputFiles(file("backup.json", collection));
    await expect(save).toBeDisabled();
    await preview.getByRole("button", { name: "Cancel" }).click();
    await page.getByRole("button", { name: "Studio", exact: true }).click();
    await page.getByTestId("player-eq").getByRole("button", { name: "Preset actions" }).click();
    await page.getByRole("button", { name: "Export preset", exact: true }).click();
    const json = JSON.parse(await download("FlacFlow JSON"));
    expect(json.preset.bands[1].q).toBeCloseTo(Math.SQRT1_2);
    await page.getByTestId("player-eq").getByRole("button", { name: "Preset actions" }).click();
    await page.getByRole("button", { name: "Export preset", exact: true }).click();
    expect(await download("Equalizer APO / AutoEq TXT")).toContain("ON LSC Fc 80 Hz Gain 3 dB Q 0.707");
  } finally {
    const current = await api.json<PresetCollection>("get", url);
    await api.json("put", url, { presets: initial.presets, revision: current.revision });
  }
});

test("audition is temporary and loading into the editor keeps EQ off", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  await page.getByTestId("player-eq-open").click();
  const editor = page.getByTestId("player-eq");
  const input = editor.getByTestId("eq-file");
  const preview = page.getByTestId("eq-import");
  await input.setInputFiles(file("Trial.txt", txt));
  await preview.getByRole("button", { name: "Listen with this preset" }).click();
  await expect(editor.locator('input[type="checkbox"]').first()).toBeChecked();
  await preview.getByRole("button", { name: "Cancel" }).click();
  await expect(editor.getByRole("checkbox")).not.toBeChecked();
  await input.setInputFiles(file("Trial.txt", txt));
  await preview.getByRole("button", { name: "Load into editor with EQ off" }).click();
  await expect(editor.getByLabel("Preset name")).toHaveValue("Trial");
  await expect(editor.getByRole("checkbox")).not.toBeChecked();
});

test("PEQ preview suggests a copy and replaces only on request", async ({ api, page }) => {
  const url = "/api/settings/eq-presets";
  const initial = await api.json<PresetCollection>("get", url);
  try {
    await page.goto("/#/settings?tab=system&section=equalizer");
    const input = page.getByTestId("eq-file");
    const preview = page.getByTestId("eq-import");
    const name = preview.getByRole("textbox");
    const save = preview.getByRole("button", { name: /Save to settings/ });
    await input.setInputFiles(file("A".repeat(90) + ".PeQ", txt));
    await expect(name).toHaveValue("A".repeat(80));
    await name.fill("  ");
    await expect(save).toBeDisabled();
    await name.fill("DAC");
    await save.click();
    await expect(preview).toHaveCount(0);
    await input.setInputFiles(file("dac.PEQ", "Preamp: -8 dB"));
    await expect(name).toHaveValue("dac (2)");
    await save.click();
    await expect(preview).toHaveCount(0);
    await input.setInputFiles(file("DAC.Txt", "Preamp: -9 dB"));
    await expect(name).toHaveValue("DAC (3)");
    await preview.getByRole("button", { name: /Replace presets/ }).click();
    await save.click();
    await expect(preview).toHaveCount(0);
    const data = await api.json<PresetCollection>("get", url);
    expect(data.presets.filter(p => /^dac/i.test(p.name))).toEqual(expect.arrayContaining([
      { name: "DAC", bands: [], preampDb: -9 }, { name: "dac (2)", bands: [], preampDb: -8 },
    ]));
  } finally {
    const current = await api.json<PresetCollection>("get", url);
    await api.json("put", url, { presets: initial.presets, revision: current.revision });
  }
});

test("compare a PEQ draft without saving or changing the current sound", async ({ api, page }) => {
  const url = "/api/settings/eq-presets";
  const initial = await api.json<PresetCollection>("get", url);
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  await page.getByTestId("player-eq-open").click();
  const editor = page.getByTestId("player-eq");
  await editor.getByTestId("eq-file").setInputFiles(file("Trial.peq", txt));
  const preview = page.getByTestId("eq-import");
  await preview.getByRole("textbox").fill("Studio trial");
  const button = preview.getByRole("button", { name: "Compare A/B" });
  await button.click();
  const comparison = preview.getByTestId("audio-comparison");
  await expect(comparison.getByTestId("comparison-levels")).toContainText("Studio trial");
  await comparison.getByRole("button", { name: "B · Equalized · Studio trial" }).click();
  await comparison.getByRole("button", { name: /Start ABX/ }).click();
  await expect(preview.getByText(/Studio trial/)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await preview.getByRole("button", { name: "Back to preview" }).click();
  await expect(button).toBeFocused();
  await expect(preview.getByRole("textbox")).toHaveValue("Studio trial");
  await preview.getByRole("button", { name: "Cancel" }).click();
  await expect(editor.getByRole("checkbox")).not.toBeChecked();
  expect(await api.json<PresetCollection>("get", url)).toEqual(initial);
});
