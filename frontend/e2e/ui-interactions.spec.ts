import { expect, test } from "./fixtures";

test("Workspace highlights a row without turning it into an action", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  const row = page.locator("tr[data-album-id]").first();
  const checkbox = row.getByRole("checkbox");
  const play = row.getByTestId("workspace-play");
  for (const control of [play, checkbox, row.getByRole("link").first()]) {
    await expect(control).toHaveCSS("cursor", "pointer");
  }
  await expect(row).not.toHaveCSS("cursor", "pointer");
  await play.hover();
  await expect(checkbox).not.toBeChecked();
  await expect(play).not.toBeFocused();
  await checkbox.check();
  const selected = await row.evaluate(el => getComputedStyle(el).backgroundColor);
  await page.mouse.move(0, 0);
  await expect(row).toHaveCSS("background-color", selected);
  await row.getByRole("link").first().click();
  await expect(page.locator('[data-cell$=":tag:TITLE"]').first()).toHaveCSS("cursor", "text");
  await expect(page.getByRole("separator").first()).toHaveCSS("cursor", "col-resize");
});

test("Tab visits each choice group once and arrows wrap with focus", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  for (const [path, first, last] of [
    ["settings?tab=appearance", "theme-option-default", "theme-option-vetro"],
    ["tools/compare", "cmp-source-reference", "cmp-source-upload"],
  ] as const) {
    await page.goto("/#/" + path);
    const start = page.getByTestId(first);
    const end = page.getByTestId(last);
    await expect(start).toBeChecked();
    await start.press("ArrowLeft");
    await expect(end).toBeChecked();
    await expect(end).toBeFocused();
    await expect(end).toHaveCSS("outline-style", "solid");
    await expect(end).toHaveCSS("outline-offset", "2px");
    await page.keyboard.press("ArrowDown");
    await expect(start).toBeFocused();
    await expect(start).toBeChecked();
    await page.keyboard.press("Tab");
    await expect(page.locator('[role="radiogroup"] :focus')).toHaveCount(0);
    await page.keyboard.press("Shift+Tab");
    await expect(start).toBeFocused();
  }
});

test("disabled actions and drag handles keep distinct cursors", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=rules");
  const action = page.getByTestId("rule-test").first();
  await expect(action).toBeDisabled();
  await expect(action).toHaveCSS("cursor", "not-allowed");
  await expect(page.getByRole("button", { name: /Trascina per riordinare la regola/ }).first()).toHaveCSS("cursor", "grab");
});

test.describe("touch", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });

  test("theme cards accept taps and archive actions fit below the field", async ({ page }) => {
    await page.goto("/#/settings?tab=appearance");
    const theme = page.getByTestId("theme-option-archivio");
    await theme.tap();
    await expect(theme).toBeChecked();
    await expect(theme).toHaveCSS("transition-duration", "0s");
    await page.goto("/#/settings?tab=cleanup&section=archive");
    const clear = page.getByTestId("archive-clear");
    await expect(clear).toBeVisible();
    const input = (await page.getByTestId("archive-dir").boundingBox())!;
    const button = (await clear.boundingBox())!;
    expect(button.y).toBeGreaterThanOrEqual(input.y + input.height);
    expect(button.height).toBeLessThanOrEqual(input.height + 2);
  });
});
