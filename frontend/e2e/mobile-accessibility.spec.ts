import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test("workspace, album and export fit with enlarged text", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  for (const [path, ready] of [
    ["", "workspace-play"], [`album/${album!.id}`, "track-grid"], ["export", "selection-summary"],
  ] as const) {
    await page.goto(`/#/${path}`);
    await expect(page.getByTestId(ready).first()).toBeVisible();
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    await checkMobileThemes(page, async () => {
      await expect(page.getByTestId(ready).first()).toBeVisible();
    });
  }
});

test("mobile player keeps transport visible and exposes secondary controls by keyboard", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").first().click();
  const more = page.getByTestId("player-more");
  await checkMobileThemes(page, async () => {
    await page.setViewportSize({ width: 320, height: 800 });
    for (const name of ["toggle", "title", "more", "close"]) {
      await expect(page.getByTestId(`player-${name}`)).toBeInViewport({ ratio: 1 });
    }
    await more.press("Enter");
    await expect(more).toHaveAttribute("aria-expanded", "true");
    const seek = page.getByTestId("player-seek");
    await expect(seek).toBeInViewport({ ratio: 1 });
    await seek.press("Escape");
    await expect(more).toBeFocused();
    await expect(seek).toBeHidden();
    await more.click();
    await page.getByTestId("player-eq-open").click();
    await expect(page.getByTestId("player-eq")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(more).toBeFocused();
  });
  await page.getByTestId("player-close").click();
  await expect(page.getByTestId("player-bar")).toBeHidden();
});
