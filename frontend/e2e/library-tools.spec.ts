import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test.use({ locale: "en-US", hasTouch: true, viewport: { width: 1440, height: 900 } });

test("Tag coverage explains how to open a workspace from both tool lists", async ({ page }) => {
  for (const menu of [false, true]) {
    await page.goto("/#/tools");
    if (menu) await page.getByTestId("nav-tools").click();
    const entry = page.getByTestId(menu ? "tools-menu-tag-coverage" : "tool-card-tag-coverage");
    await expect(entry).toContainText("missing or incomplete tags");
    await entry.click();
    await expect(page.getByText("Open a workspace to check which tags are missing from its albums.")).toBeVisible();
    await page.getByRole("link", { name: "Open a workspace" }).click();
    await expect(page).not.toHaveURL(/coverage/);
  }
});

test("Library controls and calendar use server dates and retained history", async ({ page }) => {
  await page.route("**/api/library/folders", r => r.fulfill({ json: [{ id: 1, path: "/music", available: true, kind: "export", scanned_at: null, albums: 1, tracks: 1 }] }));
  await page.route("**/api/library/listening/options?profile_id=1", r => r.fulfill({ json: { enabled: true, started_at: 1, retention_days: 365 } }));
  await page.route("**/api/library/listening?*", async r => {
    const response = await r.fetch();
    const row = { title: "2026-01-03", plays: 2, seconds: 120, unknown: 1 };
    await r.fulfill({ response, json: { ...await response.json(), ...row, today: row.title, timezone: "Europe/Rome",
      calendar_start: "2025-10-25", calendar: [row], trend: [row] } });
  });
  await page.goto("/#/library");
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await button("Tracks").click();
  await expect(button("Shared favorites")).toHaveCount(0);
  await expect(button("Shared collections")).toBeVisible();
  await expect(button("Columns")).toBeVisible();
  expect((await button("Columns").boundingBox())?.height).toBe((await button("Save view").boundingBox())?.height);
  await button("Listening statistics").click();
  await expect(page.getByText("1 play without a measured duration")).toBeVisible();
  const calendar = page.locator(".discovery-calendar");
  await expect(calendar.locator("h4")).toHaveText(["November 2025", "December 2025", "January 2026"]);
  const day = calendar.locator('[data-date="2026-01-03"]');
  await day.hover();
  await expect(calendar.getByRole("tooltip")).toContainText("January 3, 2026 · 2 plays · 2.0 min");
  await day.press("ArrowLeft");
  await expect(calendar.getByRole("tooltip")).toContainText("January 2, 2026 · 0 plays");
  await button("Previous month").click();
  await expect(button("Previous month")).toBeDisabled();
  await expect(calendar.locator('[data-date="2025-10-24"]')).toBeDisabled();
  await button("Next month").click();
  await expect(button("Next month")).toBeDisabled();
  await checkMobileThemes(page, async () => {
    await day.tap();
    await day.evaluate(el => el.scrollIntoView({ block: "center" }));
    await expect(calendar.getByRole("tooltip")).toBeVisible();
    expect(await calendar.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  });
});
