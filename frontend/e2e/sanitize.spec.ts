import { expect, test } from "./fixtures";

const DEFAULTS = { ":": " -", "/": "-", "\\": "-", "*": "", "?": "", '"': "", "<": "", ">": "", "|": "" };

test("name sanitisation: mandatory characters are locked rows, their replacement can be changed", async ({ page, request, state }) => {
  try {
    await page.goto("/#/settings?tab=export&section=names");
    const fixed = page.getByTestId("sanitize-row-fixed");
    await expect(fixed).toHaveCount(9);
    await expect(fixed.first().getByRole("button")).toHaveCount(0); // no remove button on a mandatory row

    await page.getByLabel("Sostituzione di /").fill("⧸");
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByLabel("Sostituzione di /")).toHaveValue("⧸");
    await page.reload();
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

test("path cleanup switches save, reset and discard independently", async ({ page, request, state }) => {
  const url = state.baseURL + "/api/settings/export";
  try {
    await page.goto("/#/settings?tab=export&section=names");
    const dots = page.getByRole("checkbox", { name: /Rimuovi i punti finali/ });
    const spaces = page.getByRole("checkbox", { name: /Riduci gli spazi/ });
    await expect(dots).toBeChecked();
    await dots.uncheck();
    await expect(page.getByText(/Windows e alcune condivisioni/)).toBeVisible();
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-save")).toBeHidden();
    await page.reload();
    await expect(dots).not.toBeChecked();
    await expect(spaces).toBeChecked();
    await spaces.uncheck();
    await page.getByTestId("unsaved-discard").click();
    await expect(spaces).toBeChecked();
    await expect(dots).not.toBeChecked();
  } finally {
    await request.put(url, { data: { strip_trailing_dots: true, collapse_spaces: true } });
  }
});
