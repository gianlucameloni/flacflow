import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import { THEMES } from "../src/theme";

test("hover changes the rendered card without moving it or selecting it", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/#/settings?tab=appearance");
  for (const id of THEMES) {
    await page.getByTestId(`theme-option-${id}`).click();
    const card = page.locator("[data-theme-card][aria-checked=false]").first();
    await expect(card).toHaveCSS("cursor", "pointer");
    const radius = await card.evaluate(el => getComputedStyle(el).getPropertyValue("--radius-panel").trim());
    await expect(card).toHaveCSS("border-radius", radius);
    await page.mouse.move(0, 0);
    await card.scrollIntoViewIfNeeded();
    const fill = await card.evaluate(el => getComputedStyle(el).backgroundColor);
    const original = await card.screenshot({ animations: "disabled" });
    const bounds = await card.boundingBox();
    await card.hover();
    await expect(card).not.toBeFocused();
    await expect(card).not.toBeChecked();
    await expect(card).not.toHaveCSS("background-color", fill);
    const hovered = await card.screenshot({ animations: "disabled" });
    expect(hovered.equals(original)).toBe(false);
    expect(await card.boundingBox()).toEqual(bounds);
    await page.mouse.move(0, 0);
    await expect(card).toHaveCSS("background-color", fill);
  }
});

// Keep platform-specific reference images outside the checkout.
const references = process.env.FLACFLOW_UI_REFERENCES;
if (references) {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light", reducedMotion: "reduce" });
  for (const id of THEMES) {
    test(`desktop references for ${id}`, async ({ page, api, state }) => {
      await page.addInitScript(theme => localStorage.setItem("flacflow.theme", theme), id);
      await api.openWorkspace("Acquisti/HDtracks");
      await api.applyPipeline();
      const [album] = await api.albums();
      const capture = async (screen: string) => {
        await page.mouse.move(0, 0);
        await expect.soft(page).toHaveScreenshot(`${screen}-${id}.png`, {
          animations: "disabled",
          maxDiffPixelRatio: 0.0005,
          // the export folder of the fixture has a random name
          mask: [page.getByTestId("plan-base")],
        });
      };
      await page.goto("/#/");
      await expect(page.getByTestId("workspace-play")).toBeVisible();
      await capture("workspace");
      await page.getByRole("button", { name: "Chiudi workspace" }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await capture("confirm");
      await page.keyboard.press("Escape");
      await page.goto("/#/album/" + album!.id);
      await expect(page.getByTestId("track-grid")).toBeVisible();
      await capture("album");
      await page.goto("/#/export");
      await expect(page.getByTestId("plan-header")).toBeVisible();
      await capture("export");
      const root = path.join(state.exportFlac, "Albums");
      fs.cpSync(path.join(state.source, "Acquisti/HDtracks"), root, { recursive: true });
      const folder = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
      try {
        await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
        await page.goto("/#/library");
        await expect(page.getByTestId("library-album")).toBeVisible();
        await capture("library");
      } finally {
        await api.json("delete", "/api/library/folders/" + folder.folder_id);
      }
      await page.goto("/#/settings?tab=appearance");
      await expect(page.getByTestId(`theme-option-${id}`)).toBeChecked();
      await capture("appearance");
    });

    test(`references of settings, player, guide and mobile selection for ${id}`, async ({ page, api }) => {
      await page.addInitScript(theme => localStorage.setItem("flacflow.theme", theme), id);
      await api.openWorkspace("Acquisti/HDtracks");
      const [album] = await api.albums();
      const capture = async (screen: string) => {
        await page.mouse.move(0, 0);
        await expect.soft(page).toHaveScreenshot(`${screen}-${id}.png`, {
          animations: "disabled",
          maxDiffPixelRatio: 0.0005,
          // playback stops at a different instant in every run
          mask: [page.getByTestId("player-time"), page.getByTestId("player-bar").getByRole("slider")],
        });
      };
      await page.goto("/#/settings?tab=albums&section=tags");
      await expect(page.getByTestId("schema-chip").first()).toBeVisible();
      await capture("settings-tags");
      await page.goto("/#/settings?tab=library&section=equalizer");
      await expect(page.getByTestId("section-equalizer")).toBeVisible();
      await capture("settings-equalizer");
      await page.goto(`/#/album/${album!.id}?review=normalize`);
      await expect(page.locator(".norm-dialog h2").last()).toBeVisible();
      await capture("normalize");
      await page.goto("/#/");
      await page.getByTestId("workspace-play").click();
      await page.getByTestId("player-toggle").click();
      await expect(page.getByTestId("player-bar")).toBeVisible();
      await capture("player");
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator("tr[data-album-id]").first().getByRole("checkbox").check();
      await expect(page.locator('[data-zone="selection"]')).toBeVisible();
      await capture("mobile-selection");
    });
  }
}
