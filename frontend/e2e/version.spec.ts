import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

const commit = "abcdef123456" + "0".repeat(28);
const version = "0.221.0-dev.3+abcdef123456";
const build_date = "2026-12-23T12:00:00Z";

test.use({ hasTouch: true, viewport: { width: 1440, height: 900 } });

test("edge build details work with a mouse, keyboard and touch", async ({ page }) => {
  await page.route("**/api/version", route => route.fulfill({ json: { version, commit, build_date, channel: "edge" } }));
  await page.goto("/#/");
  const badge = page.getByRole("button", { name: "DEV" });
  await expect(page.locator(".ff-brand")).toContainText("v0.221.0-dev.3");
  await badge.hover();
  await expect(badge).toHaveAttribute("title", new RegExp(commit));
  await badge.focus();
  await page.keyboard.press("Enter");
  const link = page.getByRole("link", { name: commit });
  await expect(link).toHaveAttribute("href", "https://github.com/gianlucameloni/flacflow/commit/" + commit);
  await expect(page.getByText(version, { exact: true })).toBeVisible();
  await expect(page.getByText(build_date)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(badge).toBeFocused();
  await checkMobileThemes(page, async () => {
    await badge.tap();
    await expect(link).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Escape");
    await expect(link).toBeHidden();
  });
});

test("stable versions from older servers need no build metadata", async ({ page }) => {
  await page.route("**/api/version", route => route.fulfill({ json: { version: "0.221.0" } }));
  await page.goto("/#/");
  await expect(page.locator(".ff-brand")).toContainText("v0.221.0");
  await expect(page.getByRole("button", { name: "DEV" })).toHaveCount(0);
});
