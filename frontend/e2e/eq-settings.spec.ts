import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";
import type { PresetCollection } from "../src/hooks/useEqPresets";

test.use({ locale: "en-US" });

test("browser presets transfer only on request, and the settings file leaves playback state out", async ({ api, page }) => {
  const url = "/api/settings/eq-presets";
  const initial = await api.json<PresetCollection>("get", url);
  try {
    await page.addInitScript(() => {
      if (!localStorage.getItem("flacflow.player.eqPresets")) {
        localStorage.setItem("flacflow.player.eqPresets", JSON.stringify([{ name: "Old DAC", preampDb: -3, bands: [] }]));
      }
    });
    await page.goto("/#/settings?tab=system&section=equalizer");
    await expect(page.getByRole("button", { name: "Copy to settings (1)" })).toBeVisible();
    expect(await api.json("get", url)).toEqual(initial);
    await page.getByRole("button", { name: "Copy to settings (1)" }).click();
    await page.getByRole("button", { name: "Old DAC" }).click();
    const modal = page.getByTestId("player-eq");
    await modal.getByRole("combobox", { name: "Preset", exact: true }).selectOption({ label: "Jazz" });
    await modal.getByLabel("Preset name").fill("Studio DAC");
    await modal.getByRole("button", { name: "Save preset" }).click();
    await modal.getByRole("button", { name: "Close", exact: true }).click();
    await page.reload();
    await expect(page.getByRole("button", { name: "Studio DAC" })).toBeVisible();
    const doc = await api.json<{ eq_presets: PresetCollection["presets"] }>("get", "/api/settings/file");
    const saved = doc.eq_presets.find((p) => p.name === "Studio DAC")!;
    expect(saved.bands).toHaveLength(3);
    expect(Object.keys(saved).sort()).toEqual(["bands", "name", "preampDb"]);
    await api.openWorkspace("Acquisti/HDtracks");
    await page.goto("/#/");
    await page.getByTestId("workspace-play").click();
    await page.getByTestId("player-eq-open").click();
    await modal.getByRole("combobox", { name: "Preset", exact: true }).selectOption({ label: "Studio DAC" });
    await expect(modal.getByRole("checkbox")).not.toBeChecked();
  } finally {
    const current = await api.json<PresetCollection>("get", url);
    await api.json("put", url, { presets: initial.presets, revision: current.revision });
  }
});

test.describe("preset actions", () => {
  test.use({ hasTouch: true });
  test("duplicate, rename and edit a saved preset without overwriting another one", async ({ api, page }) => {
    const url = "/api/settings/eq-presets";
    const initial = await api.json<PresetCollection>("get", url);
    try {
      await api.json("put", url, { revision: initial.revision, presets: [{ name: "DAC", bands: [], preampDb: -1 }] });
      await page.goto("/#/settings?tab=system&section=equalizer");
      const actions = page.getByTestId("eq-actions");
      const button = page.getByRole("button", { name: "Preset actions" });
      await checkMobileThemes(page, async () => {
        await button.tap();
        await actions.getByRole("button", { name: "Delete preset" }).tap();
        await expect(actions.getByRole("button", { name: "Cancel" })).toBeFocused();
        await page.keyboard.press("Escape");
        await expect(actions).toHaveCount(0);
      });
      await button.focus();
      await page.keyboard.press("Enter");
      await actions.getByRole("button", { name: "Duplicate" }).click();
      await expect(actions.getByRole("textbox")).toHaveValue("DAC (2)");
      await actions.getByRole("button", { name: "Duplicate" }).click();
      await expect(actions).toHaveCount(0);
      await button.last().click();
      await actions.getByRole("button", { name: "Rename preset" }).click();
      await actions.getByRole("textbox").fill("dac");
      await expect(actions.getByRole("button", { name: "Rename preset" })).toBeDisabled();
      await actions.getByRole("textbox").fill("Speakers");
      await actions.getByRole("button", { name: "Rename preset" }).click();
      await page.getByRole("button", { name: "Speakers" }).click();
      const modal = page.getByTestId("player-eq");
      await modal.getByLabel("Preamp (dB)").fill("-5");
      await page.keyboard.press("Tab");
      await modal.getByRole("button", { name: "Save changes" }).click();
      await expect(modal.getByRole("button", { name: "Save changes" })).toBeDisabled();
      await modal.getByLabel("Preset name").fill("DAC");
      await expect(modal.getByRole("button", { name: "Save as new" })).toBeDisabled();
      await modal.getByLabel("Preset name").fill("Office");
      await modal.getByRole("button", { name: "Save as new" }).click();
      const selector = modal.getByRole("combobox", { name: "Preset", exact: true });
      await expect(selector).toHaveValue("saved:Office");
      await selector.selectOption({ label: "Jazz" });
      await modal.getByRole("button", { name: "Preset actions" }).click();
      await expect(actions.getByRole("button", { name: /Delete|Rename/ })).toHaveCount(0);
      await page.keyboard.press("Escape");
      const data = await api.json<PresetCollection>("get", url);
      expect(data.presets.map(p => [p.name, p.preampDb])).toEqual([["DAC", -1], ["Speakers", -5], ["Office", -5]]);
    } finally {
      const current = await api.json<PresetCollection>("get", url);
      await api.json("put", url, { presets: initial.presets, revision: current.revision });
    }
  });
});

test("a conflicting edit cannot be overwritten by retrying after refresh", async ({ api, page }) => {
  const url = "/api/settings/eq-presets";
  const initial = await api.json<PresetCollection>("get", url);
  try {
    const preset = { name: "Remote", bands: [], preampDb: -1 };
    const first = await api.json<PresetCollection>("put", url, { revision: initial.revision, presets: [preset] });
    await page.goto("/#/settings?tab=system&section=equalizer");
    await page.getByRole("button", { name: "Remote", exact: true }).click();
    const modal = page.getByTestId("player-eq");
    await modal.getByLabel("Preamp (dB)").fill("-4");
    await page.keyboard.press("Tab");
    const remote = await api.json<PresetCollection>("put", url, {
      revision: first.revision, presets: [{ ...preset, preampDb: -7 }],
    });
    const save = modal.getByRole("button", { name: "Save changes" });
    await save.click();
    await expect(modal.getByText(/Presets changed/)).toBeVisible();
    await expect(save).toBeDisabled();
    expect(await api.json("get", url)).toEqual(remote);
  } finally {
    const current = await api.json<PresetCollection>("get", url);
    await api.json("put", url, { presets: initial.presets, revision: current.revision });
  }
});
