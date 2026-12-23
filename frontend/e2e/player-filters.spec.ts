import { expect, test } from "./fixtures";
import type { Page } from "@playwright/test";

async function openFilters(page: Page, lang: "en" | "it") {
  await page.addInitScript(language => {
    localStorage.setItem("flacflow.lang", language);
    if (language === "it") localStorage.setItem("flacflow.theme", "console");
  }, lang);
  await page.goto("/#/settings?tab=system&section=equalizer");
  await page.getByTestId("section-equalizer").getByRole("button", { name: lang === "en" ? "Create preset" : "Crea preset" }).click();
  const dialog = page.getByTestId("player-eq");
  await dialog.getByRole("combobox", { name: "Preset", exact: true }).selectOption({ label: "Rock" });
  return dialog;
}

test("curve and numeric filters share selection and restore only the original band after deletion", async ({ page }) => {
  const dialog = await openFilters(page, "en");
  const filters = dialog.getByRole("button", { name: "Filter settings (3)" });
  await expect(filters).toHaveAttribute("aria-expanded", "false");
  const band = dialog.getByRole("button", { name: /^Band 2 ·/ });
  await band.press("ArrowRight");
  await band.press("ArrowUp");
  await expect(band).toHaveAttribute("aria-pressed", "true");
  await filters.click();
  const rows = dialog.getByTestId("eq-band");
  await expect(rows.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(rows.nth(1).getByLabel("Frequency (Hz)")).toHaveValue("530");
  await expect(rows.nth(1).getByLabel("Gain (dB)")).toHaveValue("-1.5");
  await expect(rows.first().getByLabel("Q (width)")).toBeDisabled();
  const secondQ = rows.nth(1).getByLabel("Q (width)");
  await secondQ.fill("24");
  await secondQ.press("Enter");
  await expect(secondQ).toHaveValue("18");
  const shelfGain = rows.last().getByLabel("Gain (dB)");
  await shelfGain.fill("8");
  await shelfGain.press("Tab");
  await expect(dialog.getByRole("button", { name: /^Band 3 ·/ })).toHaveAttribute("aria-pressed", "true");
  await expect(dialog.getByText(/try a preamp setting of -8.0 dB/)).toBeVisible();
  await expect(dialog.getByLabel("Preamp (dB)")).toHaveValue("-6");
  await dialog.getByRole("button", { name: "Remove band 1" }).click();
  await expect(rows.first().getByRole("combobox")).toBeFocused();
  await dialog.getByRole("button", { name: "Restore band 1" }).click();
  await expect(rows.first().getByLabel("Frequency (Hz)")).toHaveValue("500");
  await expect(rows.first().getByLabel("Gain (dB)")).toHaveValue("-2");
  await expect(rows.first().getByLabel("Q (width)")).toHaveValue("0.9");
  await expect(shelfGain).toHaveValue("8");
  await dialog.getByRole("button", { name: "Restore band 2" }).click();
  await expect(dialog.getByText(/try a preamp setting/)).toHaveCount(0);
});

test.describe("touch controls", () => {
  test.use({ hasTouch: true, viewport: { width: 375, height: 800 } });
  test("Italian filter controls fit narrow screens and support touch and dragging", async ({ page }) => {
    const dialog = await openFilters(page, "it");
    const point = dialog.getByRole("button", { name: /^Banda 2 ·/ });
    await point.tap();
    await expect(point).toHaveAttribute("aria-pressed", "true");
    const bounds = await point.boundingBox();
    const plot = await point.locator("..").boundingBox();
    await page.mouse.move(bounds!.x + bounds!.width / 2, bounds!.y + bounds!.height / 2);
    await page.mouse.down();
    await page.mouse.move(plot!.x + plot!.width * 2 / 3, plot!.y + plot!.height / 4, { steps: 4 });
    await page.mouse.up();
    await dialog.getByRole("button", { name: "Impostazioni filtri (3)" }).tap();
    const row = dialog.getByTestId("eq-band").nth(1);
    expect(Number(await row.getByLabel("Frequenza (Hz)").inputValue())).toBeCloseTo(2000, -2);
    await expect(row.getByLabel("Guadagno (dB)")).toHaveValue("10");
    await expect(dialog.getByText(/prova una preamplificazione/)).toBeVisible();
    await row.getByRole("button", { name: "Ripristina banda 2" }).tap();
    await expect(row.getByLabel("Guadagno (dB)")).toHaveValue("-2");
    expect(await row.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await dialog.getByRole("button", { name: "Aggiungi banda" }).tap();
    await expect(dialog.getByTestId("eq-band").last().getByRole("combobox")).toBeFocused();
  });
});
