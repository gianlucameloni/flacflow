import { expect, type Page } from "@playwright/test";

export async function checkMobileThemes(page: Page, check: () => Promise<void>) {
  const size = page.viewportSize();
  await page.setViewportSize({ width: 390, height: 844 });
  // Pinned themes must also work with the opposite system preference.
  for (const [theme, colorScheme] of [
    ["default", "dark"], ["archivio", "dark"], ["console", "light"], ["vetro", "light"], ["default", "light"],
  ] as const) {
    await page.emulateMedia({ colorScheme });
    await page.evaluate(id => {
      localStorage.setItem("flacflow.theme", id);
      window.dispatchEvent(new StorageEvent("storage", { key: "flacflow.theme", newValue: id }));
    }, theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth), { message: theme }).toBeLessThanOrEqual(1);
    await check();
  }
  if (size) await page.setViewportSize(size);
}
