import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test("the player retains an unsaved EQ draft when inspecting the signal and spectrum", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  await page.getByTestId("player-toggle").click();
  const open = page.getByTestId("player-eq-open");
  await open.click();
  const dialog = page.getByRole("dialog", { name: "Equalizer & analysis" });
  const presetName = dialog.getByLabel("Preset name", { exact: true });
  await presetName.fill("Desk speakers");
  const eq = dialog.getByRole("tab", { name: "Equalizer" });
  await eq.press("End");
  await expect(dialog.getByRole("tab", { name: "Signal path" })).toBeFocused();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(0);
  await dialog.getByRole("tab", { name: "Spectrogram" }).click();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(1);
  await eq.click();
  await expect(presetName).toHaveValue("Desk speakers");
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(0);
  await checkMobileThemes(page, async () => {
    await expect(dialog.getByRole("tablist")).toBeInViewport();
    await expect(dialog.getByTestId("analysis-seek")).toBeInViewport();
    expect(await dialog.locator(":scope > [data-dialog-body]").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  });
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
});
