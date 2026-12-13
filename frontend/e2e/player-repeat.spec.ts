import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./fixtures";

test.use({ locale: "en-US" });

async function seekTo(slider: Locator, tenths: number) {
  await slider.press("Home");
  for (let i = 0; i < tenths; i++) await slider.press("ArrowRight");
}

async function markPassage(page: Page) {
  const panel = page.getByTestId("player-repeat");
  const slider = page.getByTestId("player-seek");
  await page.getByTestId("player-repeat-open").click();
  await seekTo(slider, 2);
  await panel.getByRole("button", { name: "Set A here" }).click();
  await seekTo(slider, 9);
  await panel.getByRole("button", { name: "Set B here" }).click();
  return panel;
}

test("A–B repeat validates the range, loops without reloading and stops from the player bar", async ({ api, page }) => {
  await page.addInitScript(() => {
    const clock = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, "currentTime")!;
    const seeks: number[] = [];
    Object.assign(window, { repeatSeeks: seeks });
    Object.defineProperty(HTMLMediaElement.prototype, "currentTime", {
      ...clock,
      set(time: number) {
        seeks.push(time);
        clock.set!.call(this, time);
      },
    });
  });
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("track-play").first().click();
  const play = page.getByTestId("player-toggle");
  await expect(play).toHaveAccessibleName("Pause");
  await play.click();
  const repeat = page.getByTestId("player-repeat-open");
  const slider = page.getByTestId("player-seek");
  await repeat.click();
  const panel = page.getByTestId("player-repeat");
  await seekTo(slider, 2);
  await panel.getByRole("button", { name: "Set A here" }).click();
  await seekTo(slider, 3);
  await panel.getByRole("button", { name: "Set B here" }).click();
  await expect(panel.getByRole("alert")).toContainText("at least 0.5 seconds");
  const enable = panel.getByRole("button", { name: "Repeat passage" });
  await expect(enable).toBeDisabled();

  await seekTo(slider, 9);
  await panel.getByRole("button", { name: "Set B here" }).click();
  await expect(repeat).toHaveAttribute("data-active", "false");
  await expect(panel.getByTestId("repeat-start")).toContainText("0:00.2");
  await expect(panel.getByTestId("repeat-end")).toContainText("0:00.9");

  // Clear the intentional seeks: activation plus native return to A are separate assignments.
  await page.evaluate(() => { (window as unknown as { repeatSeeks: number[] }).repeatSeeks.length = 0; });
  await enable.click();
  await expect(repeat).toHaveAccessibleName("Stop A–B repeat");
  await expect(play).toHaveAccessibleName("Play");
  await play.click();
  const returns = () => page.evaluate(() => (window as unknown as { repeatSeeks: number[] }).repeatSeeks
    .filter((time) => Math.abs(time - 0.2) < 0.01).length);
  await expect.poll(returns).toBeGreaterThanOrEqual(2);
  const title = await page.getByTestId("player-title").textContent();

  await page.getByTestId("player-eq-open").click();
  const eq = page.getByTestId("player-eq");
  await eq.getByRole("checkbox", { name: "Enable equalizer" }).check();
  await eq.getByRole("button", { name: "Close", exact: true }).click();
  await expect.poll(returns).toBeGreaterThanOrEqual(3);
  await expect(page.getByTestId("player-title")).toHaveText(title!);
  await repeat.click();
  await expect(repeat).toHaveAttribute("data-active", "false");

  await play.click();
  await repeat.click();
  await expect(panel.getByTestId("repeat-start")).toContainText("0:00.2");
  await enable.click();
  await slider.press("Home");
  await expect(repeat).toHaveAttribute("data-active", "false");
  await page.getByTestId("player-next").click();
  await repeat.click();
  await expect(panel.getByTestId("repeat-start")).toContainText("Start unset");
  await expect(panel.getByTestId("repeat-end")).toContainText("End unset");
});

test("prepared export audio uses repeat and clears the markers when changing destination", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await expect(page.getByTestId("start-export")).toBeEnabled();
  await page.getByTestId("plan-rows").locator("summary").click();
  const listen = page.getByTestId("listen-export");
  await listen.and(page.getByRole("button", { name: /\.mp3$/i })).first().click();
  const play = page.getByTestId("player-toggle");
  await expect(play).toHaveAccessibleName("Pause");
  await play.click();
  const panel = await markPassage(page);
  await panel.getByRole("button", { name: "Repeat passage" }).click();
  const repeat = page.getByTestId("player-repeat-open");
  await expect(repeat).toHaveAttribute("data-active", "true");
  await expect(page.getByTestId("player-seek")).toHaveValue("0.2");

  await listen.and(page.getByRole("button", { name: /\.flac$/i })).first().click();
  await expect(page.getByTestId("player-title")).toContainText(".flac");
  await expect(repeat).toHaveAttribute("data-active", "false");
  await repeat.click();
  await expect(panel.getByTestId("repeat-start")).toContainText("Start unset");
});
