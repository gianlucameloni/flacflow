import { expect, test } from "./fixtures";

const DEFAULTS = { ":": " -", "/": "-", "\\": "-", "*": "", "?": "", '"': "", "<": "", ">": "", "|": "" };

test("name sanitisation: mandatory characters are locked rows, their replacement can be changed", async ({ page, request, state }) => {
  try {
    await page.goto("/#/settings?tab=export");
    await page.getByRole("tab", { name: "Sanificazione nomi" }).or(page.getByRole("radio", { name: "Sanificazione nomi" })).first().click();
    const fixed = page.getByTestId("sanitize-row-fixed");
    await expect(fixed).toHaveCount(9);
    await expect(fixed.first().getByRole("button")).toHaveCount(0); // no remove button on a mandatory row

    await page.getByLabel("Sostituzione di /").fill("⧸");
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByLabel("Sostituzione di /")).toHaveValue("⧸");
    await page.reload();
    await page.getByRole("tab", { name: "Sanificazione nomi" }).or(page.getByRole("radio", { name: "Sanificazione nomi" })).first().click();
    await expect(page.getByLabel("Sostituzione di /")).toHaveValue("⧸");
    await expect(page.getByTestId("sanitize-row-fixed")).toHaveCount(9);

    // a character listed twice blocks the save
    await page.getByRole("button", { name: "Carattere" }).click();
    await page.getByTestId("sanitize-row").last().getByRole("textbox", { name: "Carattere", exact: true }).fill("/");
    await expect(page.getByTestId("sanitize-duplicates")).toBeVisible();
    await expect(page.getByTestId("unsaved-save")).toBeDisabled();
    await page.getByTestId("unsaved-discard").click();
  } finally {
    await request.put(`${state.baseURL}/api/settings/export`, { data: { replacements: DEFAULTS } });
  }
});
