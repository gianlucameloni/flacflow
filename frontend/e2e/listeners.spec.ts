import { expect, test } from "./fixtures";

test("listeners can switch without an account and remove a profile after reviewing it", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  const path = "/api/library/listeners";
  const list = () => api.json<{ id: number; name: string }[]>("get", path);
  const initial = await list();
  const url = "/#/settings?tab=library&section=listeners";
  try {
    await page.goto(url);
    const section = page.getByTestId("section-listeners");
    await expect(section.getByText("Default profile")).toBeVisible();
    const select = section.getByRole("combobox", { name: "Listening profile", exact: true });
    await expect(select).toHaveCount(0);
    await section.getByRole("button", { name: "Add listening profile" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Profile name").fill("Anna");
    await dialog.getByLabel("Profile name").press("Enter");
    await expect(select).toBeVisible();
    await select.selectOption({ label: "Anna" });
    await page.reload();
    await expect(select.locator("option:checked")).toHaveText("Anna");
    await page.goto("/#/library");
    await expect(page.getByRole("combobox", { name: "Listening profile", exact: true }).locator("option:checked")).toHaveText("Anna");
    await page.goto(url);
    await section.locator("section").filter({ has: page.getByRole("heading", { name: "Anna" }) }).getByRole("button", { name: "Profile details" }).click();
    await expect(dialog).toContainText("Plays · 0");
    await dialog.getByRole("button", { name: "Delete profile and listening data" }).click();
    await expect(select).toHaveCount(0);
    expect(await list()).toEqual(initial);
  } finally {
    for (const row of await list()) {
      if (!initial.some(old => old.id === row.id) && row.name === "Anna") {
        const item = path + "/" + row.id;
        await api.json("delete", item, await api.json("get", item));
      }
    }
  }
});

test.describe("profile controls across themes", () => {
  test.use({ hasTouch: true });
  for (const [theme, scheme] of [["default", "light"], ["default", "dark"], ["archivio", "light"], ["console", "dark"], ["vetro", "light"]] as const) {
    test(`${theme} ${scheme} supports touch and keyboard at both widths`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.addInitScript(id => {
        localStorage.setItem("flacflow.theme", id);
        localStorage.setItem("flacflow.lang", "en");
      }, theme);
      await page.goto("/#/settings?tab=library&section=listeners");
      const section = page.getByTestId("section-listeners");
      const add = section.getByRole("button", { name: "Add listening profile" });
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: 900 });
        await expect(add).toBeVisible();
        if (width === 390) await add.tap();
        else await add.press("Enter");
        const dialog = page.getByRole("dialog");
        await expect(dialog.getByLabel("Profile name")).toBeVisible();
        await expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
        expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
        await page.keyboard.press("Escape");
        await expect(dialog).toHaveCount(0);
        expect(await section.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
      }
    });
  }
});
