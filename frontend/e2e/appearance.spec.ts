import { expect, test } from "./fixtures";

const THEMES = ["default", "archivio", "console", "vetro"] as const;

test("switch themes in Settings > System > Appearance, persist across reload, and open via aliases and CommandMenu", async ({ page }) => {
  await page.goto("/#/settings?tab=system&section=appearance");
  await expect(page.getByTestId("section-appearance")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "default");
  await expect(page.getByTestId("theme-option-default")).toHaveAttribute("aria-checked", "true");

  for (const theme of ["archivio", "console", "vetro"] as const) {
    await page.getByTestId(`theme-option-${theme}`).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.getByTestId(`theme-option-${theme}`)).toHaveAttribute("aria-checked", "true");
    await expect.poll(() => page.evaluate(() => localStorage.getItem("flacflow.theme"))).toBe(theme);
  }

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "vetro");
  await expect(page.getByTestId("theme-option-vetro")).toHaveAttribute("aria-checked", "true");

  // Legacy/short aliases land on system#appearance
  await page.goto("/#/settings?tab=theme");
  await expect(page.getByTestId("settings-content")).toHaveAttribute("data-section", "system#appearance");
  await page.goto("/#/settings?tab=appearance");
  await expect(page.getByTestId("settings-content")).toHaveAttribute("data-section", "system#appearance");

  // Reachable from CommandMenu (⌘K)
  await page.goto("/#/");
  await page.getByTestId("command-menu-button").click();
  await page.getByTestId("command-menu").getByRole("combobox").fill("Aspetto");
  await page.getByTestId("command-menu").getByRole("option", { name: /Aspetto/ }).first().click();
  await expect(page.getByTestId("settings-content")).toHaveAttribute("data-section", "system#appearance");

  // Reset back to default
  await page.getByTestId("theme-option-default").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "default");
});

test("color schemes: archivio stays light in OS dark mode, console and vetro stay dark in OS light mode", async ({ page }) => {
  const luminance = () =>
    page.evaluate(() => {
      const c = document.createElement("canvas");
      c.width = 1;
      c.height = 1;
      const ctx = c.getContext("2d")!;
      ctx.fillStyle = getComputedStyle(document.body).backgroundColor;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
      return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
    });

  await page.goto("/#/settings?tab=system&section=appearance");

  // OS dark mode: default is dark, archivio stays light
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByTestId("theme-option-default").click();
  expect(await luminance()).toBeLessThan(60);

  await page.getByTestId("theme-option-archivio").click();
  expect(await luminance()).toBeGreaterThan(200);

  // OS light mode: default is light, console and vetro stay dark
  await page.emulateMedia({ colorScheme: "light" });
  await page.getByTestId("theme-option-default").click();
  expect(await luminance()).toBeGreaterThan(200);

  await page.getByTestId("theme-option-console").click();
  expect(await luminance()).toBeLessThan(50);

  await page.getByTestId("theme-option-vetro").click();
  expect(await luminance()).toBeLessThan(50);
});

test("every theme renders Workspace, Album, Export, Library, Settings, Player and CommandMenu cleanly without errors or overflow", async ({ page, api }) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(`console.error: ${msg.text()}`);
  });

  await api.openWorkspace("Acquisti/HDtracks");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(0);
  const albumId = albums[0]!.id;

  const assertNoOverflow = async (label: string) => {
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `horizontal overflow on ${label}`).toBeLessThanOrEqual(1);
  };

  await page.setViewportSize({ width: 1280, height: 800 });

  for (const theme of THEMES) {
    await page.goto("/#/settings?tab=system&section=appearance");
    await page.getByTestId(`theme-option-${theme}`).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await assertNoOverflow(`${theme}/settings`);

    // Workspace + start player
    await page.goto("/#/");
    await expect(page.getByTestId("flow-steps")).toBeVisible();
    await expect(page.locator(`[data-album-id="${albumId}"]`)).toBeVisible();
    await assertNoOverflow(`${theme}/workspace`);

    await page.getByTestId("workspace-play").first().click();
    await expect(page.getByTestId("player-bar")).toBeVisible();

    if (theme === "archivio") {
      const headerBox = await page.locator("header.ff-header").boundingBox();
      const mainBox = await page.locator("main#main-content").boundingBox();
      const playerBox = await page.getByTestId("player-bar").boundingBox();
      expect(headerBox).not.toBeNull();
      expect(mainBox).not.toBeNull();
      expect(playerBox).not.toBeNull();
      expect(headerBox!.width).toBeLessThan(320);
      expect(headerBox!.height).toBeGreaterThan(600);
      expect(mainBox!.x).toBeGreaterThanOrEqual(headerBox!.width - 2);
      expect(playerBox!.x).toBeGreaterThanOrEqual(headerBox!.width - 2);
      const headerH = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--header-h").trim());
      expect(headerH).toBe("0px");
    }

    if (theme === "vetro") {
      const playerBox = await page.getByTestId("player-bar").boundingBox();
      expect(playerBox).not.toBeNull();
      expect(playerBox!.y + playerBox!.height).toBeLessThan(800);
    }

    // Album workbench
    await page.goto(`/#/album/${albumId}`);
    await expect(page.getByTestId("album-header")).toBeVisible();
    await assertNoOverflow(`${theme}/album`);

    // Export preview
    await page.goto("/#/export");
    await expect(page.getByTestId("flow-steps")).toBeVisible();
    await assertNoOverflow(`${theme}/export`);

    // Library
    await page.goto("/#/library");
    await expect(page.locator("main#main-content")).toBeVisible();
    await assertNoOverflow(`${theme}/library`);

    // Command menu opens cleanly
    await page.getByTestId("command-menu-button").click();
    await expect(page.getByTestId("command-menu")).toBeVisible();
    await page.keyboard.press("Escape");

    // Close player bar cleanly
    await page.getByTestId("player-close").click();
    await expect(page.getByTestId("player-bar")).toHaveCount(0);
  }

  // Narrow viewport check for Archivio sidebar fallback
  await page.setViewportSize({ width: 640, height: 900 });
  await page.goto("/#/settings?tab=system&section=appearance");
  await page.getByTestId("theme-option-archivio").click();
  await page.goto("/#/");
  const narrowMain = await page.locator("main#main-content").boundingBox();
  expect(narrowMain).not.toBeNull();
  expect(narrowMain!.x).toBeLessThan(40);
  await assertNoOverflow("archivio/narrow-workspace");

  expect(errors).toEqual([]);
});
