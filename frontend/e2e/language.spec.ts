import { expect, test } from "./fixtures";

test("English UI: switch language in Settings > System > Language and back", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/settings?tab=system&section=language");
  const select = page.getByTestId("language-select");
  await expect(select).toBeVisible();

  await select.selectOption("en");
  await page.goto("/#/");
  await expect(page.getByRole("heading", { name: "Workspace" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Close workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Go to export/ })).toBeVisible();
  await page.getByTestId("workspace-guide-menu").click();
  await expect(page.getByTestId("run-pipeline")).toContainText(/rules/i);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("link", { name: "Settings" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");

  await page.goto("/#/settings?tab=system&section=language");
  await page.getByTestId("language-select").selectOption("it");
  await page.goto("/#/");
  await expect(page.getByRole("button", { name: "Chiudi workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Impostazioni" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "it");
});

test("only the chosen catalog loads at startup and a failed switch keeps the current language", async ({ page }) => {
  let attempts = 0;
  await page.route(/\/assets\/en-[^/]+\.js$/, route => {
    attempts++;
    return route.abort();
  });
  await page.goto("/#/settings?tab=system&section=language");
  const select = page.getByTestId("language-select");
  await expect(select).toBeVisible();
  expect(attempts).toBe(0);
  await select.selectOption("en");
  await expect(page.getByText(/Impossibile caricare la lingua scelta/)).toBeVisible();
  expect(attempts).toBe(1);
  await expect(page.locator("html")).toHaveAttribute("lang", "it");
  await expect(select).toHaveValue("auto");
  expect(await page.evaluate(() => localStorage.getItem("flacflow.lang"))).toBeNull();
});

test("a missing startup catalog falls back without changing the saved choice", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.route(/\/assets\/en-[^/]+\.js$/, route => route.abort());
  await page.goto("/#/");
  await expect(page.getByRole("link", { name: "Impostazioni" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "it");
  expect(await page.evaluate(() => localStorage.getItem("flacflow.lang"))).toBe("en");
});

test("switch between loaded languages offline", async ({ page, context }) => {
  await page.goto("/#/settings?tab=system&section=language");
  const select = page.getByTestId("language-select");
  await select.selectOption("en");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await context.setOffline(true);
  try {
    await select.selectOption("it");
    await expect(page.getByRole("link", { name: "Impostazioni" })).toBeVisible();
    await select.selectOption("en");
    await expect(page.getByRole("link", { name: "Settings" })).toBeVisible();
  } finally {
    await context.setOffline(false);
  }
});
