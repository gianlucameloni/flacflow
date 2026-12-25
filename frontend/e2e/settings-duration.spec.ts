import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test.use({ locale: "en-US", hasTouch: true, viewport: { width: 1440, height: 900 } });

const general = "/api/settings/general";
for (const [section, id, key, custom] of [
  ["automation&section=purchases", "purchases-interval", "purchases_interval_min", 26],
  ["albums&section=checks", "cover-min-side", "cover_min_side", 810],
] as const) {
  test(`${id} remembers the last enabled value after a reload`, async ({ page, api }) => {
    const original = await api.json<Record<string, number>>("get", general);
    try {
      await api.json("put", general, { [key]: custom });
      await page.goto("/#/settings?tab=" + section);
      const toggle = page.getByTestId(id + "-enabled");
      const field = page.getByTestId(id);
      await expect(field).toHaveValue(String(custom));
      await field.fill("0");
      await expect(page.getByTestId("unsaved-save")).toBeDisabled();
      await toggle.press("Space");
      await expect(field).toBeDisabled();
      await page.getByTestId("unsaved-save").click();
      await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
      await page.reload();
      await expect(toggle).not.toBeChecked();
      await expect(field).toBeDisabled();
      await expect(field).toHaveValue(String(custom));
      await toggle.tap();
      await expect(field).toBeEnabled();
      await page.getByTestId(id + "-default").click();
      await expect(field).toHaveValue(String(original["default_" + key]));
      await page.getByTestId("unsaved-discard").click();
      await expect(toggle).not.toBeChecked();
      await expect(field).toHaveValue(String(custom));
    } finally {
      await api.json("put", general, { [key]: original[key] });
    }
  });
}

test("a shorter export history needs confirmation for the selected number of days", async ({ api, page }) => {
  const { history_retention_days } = await api.json<{ history_retention_days: number }>("get", general);
  try {
    await api.json("put", general, { history_retention_days: 0 });
    await page.goto("/#/settings?tab=export&section=history");
    const days = page.getByTestId("history-retention-days");
    const confirm = page.getByTestId("confirm-history-expiry");
    await expect(days).toBeDisabled();
    await page.getByTestId("history-retention-forever").press("ArrowDown");
    await days.fill("10");
    await expect(page.getByTestId("unsaved-save")).toBeDisabled();
    await confirm.check();
    await expect(page.getByTestId("unsaved-save")).toBeEnabled();
    await days.fill("20");
    await expect(confirm).not.toBeChecked();
    await days.fill("36501");
    await expect(confirm).toHaveCount(0);
    await page.getByTestId("history-retention-default").click();
    await expect(days).toHaveValue("90");
    await confirm.check();
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(days).toBeEnabled();
    await expect(days).toHaveValue("90");
  } finally {
    await api.json("put", general, { history_retention_days });
  }
});

test("listening history keeps recording and expiry independent", async ({ page, api }) => {
  const url = "/api/library/listening/options";
  const { enabled, retention_days } = await api.json<{ enabled: boolean; retention_days: number }>("get", url);
  try {
    await api.json("put", url, { enabled: false, retention_days: 0 });
    await page.goto("/#/settings?tab=library&section=privacy");
    const section = page.getByTestId("section-privacy");
    const days = section.getByTestId("listening-retention-days");
    const save = section.getByRole("button", { name: "Save", exact: true });
    await expect(days).toBeDisabled();
    await section.getByTestId("listening-retention-limited").tap();
    await days.fill("366");
    await expect(save).toBeDisabled();
    await days.fill("1");
    await expect(days.locator("..")).toContainText(/day(?!s)/);
    await days.fill("45");
    await save.click();
    await page.getByRole("dialog").getByRole("button", { name: "Remove", exact: true }).click();
    await expect(save).toBeDisabled();
    await page.reload();
    await expect(days).toHaveValue("45");
    await checkMobileThemes(page, async () => {
      await expect(days).toBeEnabled();
      expect(await section.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await section.getByTestId("listening-retention-default").tap();
    await expect(days).toBeDisabled();
    await save.click();
    await expect.poll(() => api.json("get", url)).toMatchObject({ enabled: false, retention_days: 0 });
  } finally {
    await api.json("put", url, { enabled, retention_days });
  }
});
