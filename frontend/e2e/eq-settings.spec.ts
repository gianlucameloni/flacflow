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
