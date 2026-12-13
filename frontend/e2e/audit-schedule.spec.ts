import { test, expect } from "./fixtures";

test.use({ locale: "en-US" });

test("save a scheduled duplicate check, reload and disable it", async ({ page, state, api }) => {
  const url = "/api/folder-check/schedule";
  try {
    await page.goto("/#/tools/folder-check");
    await page.getByRole("button", { name: /Choose folder/ }).click();
    const picker = page.getByTestId("folder-picker");
    await picker.getByRole("button", { name: state.exportFlac, exact: true }).click();
    await picker.getByRole("button", { name: "Choose this folder" }).click();
    await page.getByRole("checkbox", { name: /Find identical/ }).check();
    await page.locator("summary").filter({ hasText: "Scheduled folder check" }).click();
    await page.getByRole("combobox", { name: "Scheduled folder check" }).selectOption("1");
    await page.getByRole("button", { name: "Schedule selected folder" }).click();
    await expect(page.getByText(/Next check/)).toBeVisible();
    await page.reload();
    await expect(page.getByText(/Every day · Next check/)).toBeVisible();
    expect(await api.json("get", url)).toMatchObject({ days: 1, duplicates: true, path: state.exportFlac });
    await page.getByRole("button", { name: "Turn off schedule" }).click();
    await expect(page.getByText(/Next check/)).toHaveCount(0);
  } finally {
    await api.json("put", url, { days: 0 });
  }
});
