import { expect, test } from "./fixtures";

const DEFAULTS = { "/": "／", "\\": "＼", ":": "：", "*": "＊", "?": "？", '"': "＂", "<": "＜", ">": "＞", "|": "｜" };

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

test("Unicode edits sync both ways and resetting saved rules needs a save", async ({ page, request, state }) => {
  const url = state.baseURL + "/api/settings/export";
  try {
    await request.put(url, { data: { replacements: { ...DEFAULTS, "/": "-", "?": "", "@": "at" } } });
    await page.goto("/#/settings?tab=export&section=names");
    const slash = page.getByLabel("Sostituzione di /");
    const codes = page.getByLabel("Unicode per /");
    const save = page.getByTestId("unsaved-save");
    await expect(codes).toHaveValue("U+002D");
    await expect(page.getByLabel("Unicode per ?")).toHaveValue("");
    await page.locator(".card").filter({ has: codes }).getByRole("button", { name: "Valori predefiniti" }).click();
    await expect(slash).toHaveValue("／");
    await expect(codes).toHaveValue("U+FF0F");
    await expect(page.getByTestId("sanitize-row")).toHaveCount(0);
    await page.getByTestId("unsaved-discard").click();
    await expect(slash).toHaveValue("-");
    await codes.fill("U+D800");
    await expect(save).toBeDisabled();
    await expect(codes).toHaveAttribute("aria-invalid", "true");
    await codes.fill("U+0020 U+002D");
    await expect(slash).toHaveValue(" -");
    await slash.fill("🎵");
    await expect(codes).toHaveValue("U+1F3B5");
    await page.getByLabel("Unicode per @").fill("");
    await expect(page.getByLabel("Sostituzione di @", { exact: true })).toHaveValue("");
    await codes.fill("ff0f");
    await save.click();
    await expect(save).toBeHidden();
    await page.reload();
    await expect(codes).toHaveValue("U+FF0F");
    await expect(page.getByLabel("Unicode per @")).toHaveValue("");
  } finally {
    await request.put(url, { data: { replacements: DEFAULTS } });
  }
});

test("dot-only rule saves Unicode, can be disabled and respects global dot rules", async ({ page, request, state }) => {
  const url = state.baseURL + "/api/settings/export";
  try {
    await page.goto("/#/settings?tab=export&section=names");
    const row = page.getByTestId("sanitize-row-dots");
    const value = row.getByRole("textbox").first();
    const codes = row.getByRole("textbox").last();
    const save = page.getByTestId("unsaved-save");
    await expect(codes).toHaveValue("U+FF0E");
    await codes.fill("U+00B7");
    await expect(value).toHaveValue("·");
    await save.click();
    await expect(save).toBeHidden();
    await page.reload();
    await expect(value).toHaveValue("·");
    await value.clear();
    await save.click();
    await expect(save).toBeHidden();
    await page.reload();
    await expect(value).toHaveValue("");
    await page.locator(".card").filter({ has: codes }).getByRole("button", { name: "Valori predefiniti" }).click();
    await expect(value).toHaveValue("．");
    await page.getByRole("button", { name: "Carattere" }).click();
    await page.getByTestId("sanitize-row").last().getByRole("textbox", { name: "Carattere", exact: true }).fill(".");
    await expect(value).toBeDisabled();
    await expect(save).toBeEnabled();
  } finally {
    await request.put(url, { data: { dots_only: "．", replacements: DEFAULTS } });
  }
});
