import { expect, test } from "./fixtures";

test("English UI: switch language in Settings > General and back", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/settings?tab=general");
  const select = page.getByTestId("language-select");
  await expect(select).toBeVisible();

  await select.selectOption("en");
  await page.goto("/#/");
  await expect(page.getByRole("heading", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Close workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Go to export/ })).toBeVisible();
  await expect(page.getByTestId("run-pipeline")).toContainText("Run pipeline");
  await expect(page.getByRole("link", { name: "Settings" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");

  await page.goto("/#/settings?tab=general");
  await page.getByTestId("language-select").selectOption("it");
  await page.goto("/#/");
  await expect(page.getByRole("button", { name: "Chiudi workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Impostazioni" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "it");
});
