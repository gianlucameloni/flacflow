import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test("the player retains an unsaved EQ draft when inspecting the signal and spectrum", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  await page.getByTestId("player-toggle").click();
  const open = page.getByTestId("player-eq-open");
  await open.click();
  const dialog = page.getByRole("dialog", { name: "Equalizer & analysis" });
  const presetName = dialog.getByLabel("Preset name", { exact: true });
  await presetName.fill("Desk speakers");
  const eq = dialog.getByRole("tab", { name: "Equalizer" });
  await eq.press("End");
  await expect(dialog.getByRole("tab", { name: "Signal path" })).toBeFocused();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(0);
  await dialog.getByRole("tab", { name: "Spectrogram" }).click();
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(1);
  await eq.click();
  await expect(presetName).toHaveValue("Desk speakers");
  await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(0);
  await checkMobileThemes(page, async () => {
    await expect(dialog.getByRole("tablist")).toBeInViewport();
    await expect(dialog.getByTestId("analysis-seek")).toBeInViewport();
    expect(await dialog.locator(":scope > [data-dialog-body]").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  });
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
});

test("comparison only starts on activation and respects paused playback", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  const player = page.getByTestId("player-toggle");
  await expect(player).toHaveAccessibleName("Pause");
  await player.click();
  await page.getByTestId("player-eq-open").click();
  const dialog = page.getByTestId("player-eq");
  const eq = dialog.getByRole("tab", { name: "Equalizer" });
  const tab = dialog.getByRole("tab", { name: "A/B & ABX" });
  await expect(tab).toBeEnabled();
  await eq.press("ArrowRight");
  await expect(tab).toBeFocused();
  await expect(eq).toHaveAttribute("aria-selected", "true");
  const compare = dialog.getByTestId("audio-comparison");
  await expect(compare).toHaveCount(0);
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByRole("tab", { name: "Spectrogram" })).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Enter");
  await expect(compare).toBeFocused();
  const levels = compare.getByTestId("comparison-levels");
  await expect(levels).toBeVisible();
  const progress = compare.getByRole("progressbar", { name: "Loop position" });
  await expect.poll(async () => Number(await progress.getAttribute("aria-valuenow"))).toBeGreaterThan(0);
  await page.keyboard.press("b");
  await expect(compare.getByRole("button", { name: "B · Equalized" })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("a");
  await expect(compare.getByRole("button", { name: "A · Original" })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Space");
  await expect(compare.getByRole("button", { name: "Play loop" })).toBeVisible();
  await expect(compare.getByText("Paused · A · Original")).toBeVisible();
  const frozen = await progress.getAttribute("aria-valuenow");
  await page.keyboard.press("b");
  await expect(compare.getByText(/Paused · B · Equalized/)).toBeVisible();
  await expect(progress).toHaveAttribute("aria-valuenow", frozen!);
  await page.keyboard.press("Space");
  await compare.getByRole("spinbutton", { name: "Length (seconds)" }).fill("1");
  await compare.getByRole("spinbutton", { name: "Start (seconds)" }).fill("0");
  await compare.getByRole("button", { name: "Prepare passage" }).click();
  await expect(levels).toBeVisible();
  await compare.focus();
  await page.keyboard.press("ArrowRight");
  const start = compare.getByRole("spinbutton", { name: "Start (seconds)" });
  await expect(start).toHaveValue("1");
  await page.keyboard.press("ArrowLeft");
  await expect(start).toHaveValue("0");
  await expect(levels).toBeVisible();
  await compare.getByRole("button", { name: /Start ABX/ }).click();
  await expect(levels).toHaveCount(0);
  await page.keyboard.press("x");
  await expect(compare.getByRole("button", { name: "X is A" })).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(levels).toBeVisible();
  await checkMobileThemes(page, async () => {
    expect(await compare.evaluate(el => el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  });
  await page.keyboard.press("Escape");
  await expect(eq).toHaveAttribute("aria-selected", "true");
  await expect(player).toHaveAccessibleName("Play");
  await dialog.getByRole("button", { name: "Compare A/B" }).click();
  await expect(levels).toBeVisible();
  await compare.getByRole("button", { name: "Edit EQ" }).click();
  await expect(eq).toBeFocused();
  await expect(player).toHaveAccessibleName("Play");
});

test.describe("touch", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });

  test("changing tracks during comparison leaves the new track in normal playback", async ({ api, page }) => {
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await api.openWorkspace("Acquisti/HDtracks");
    await page.goto("/#/");
    await page.getByTestId("workspace-play").tap();
    const player = page.getByTestId("player-toggle");
    await expect(player).toHaveAccessibleName("Pause");
    await player.tap();
    await page.getByTestId("player-more").tap();
    await page.getByTestId("player-eq-open").tap();
    const dialog = page.getByTestId("player-eq");
    await dialog.getByRole("tab", { name: "A/B & ABX" }).tap();
    await expect(dialog.getByTestId("comparison-levels")).toBeVisible();
    const group = dialog.getByRole("group", { name: "Loop and references" });
    const a = group.getByRole("button", { name: "A · Original" });
    const b = group.getByRole("button", { name: /B · Equalized/ });
    const fill = () => a.evaluate(el => getComputedStyle(el).background);
    await checkMobileThemes(page, async () => {
      await a.tap();
      await expect(a).toHaveAttribute("aria-pressed", "true");
      const selected = await fill();
      await b.tap();
      await expect(b).toHaveAttribute("aria-pressed", "true");
      await expect.poll(fill).not.toBe(selected);
      await expect(group.getByText(/Playing · B · Equalized/)).toBeVisible();
      expect(await group.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await dialog.getByRole("button", { name: /Start ABX/ }).tap();
    // Simulate a transport command from outside the modal (for example a media key).
    await page.getByTestId("player-next").evaluate((el: HTMLButtonElement) => el.click());
    await expect(dialog.getByTestId("audio-comparison")).toHaveCount(0);
    await expect(dialog.getByRole("tab", { name: "Equalizer" })).toHaveAttribute("aria-selected", "true");
    await expect(dialog.getByRole("tab", { name: "Signal path" })).toBeEnabled();
    await expect(player).toHaveAccessibleName("Pause");
  });
});

test("Italian analysis controls fit a short or narrow screen with larger text", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "it"));
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.addStyleTag({ content: "html {font-size:125%!important}" });
  await page.getByTestId("workspace-play").click();
  await page.getByTestId("player-toggle").click();
  await page.getByTestId("player-eq-open").click();
  const dialog = page.getByTestId("player-eq");
  for (const [width, height] of [[320, 568], [740, 340]] as const) {
    await page.setViewportSize({ width, height });
    await dialog.getByRole("tab").first().click();
    await expect(dialog.getByTestId("analysis-seek")).toBeInViewport({ ratio: 1 });
    const body = dialog.locator(":scope > [data-dialog-body]");
    expect(await body.evaluate(el => el.clientHeight)).toBeGreaterThan(140);
    expect(await body.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await dialog.getByRole("tab", { name: "A/B & ABX" }).click();
    await expect(dialog.getByRole("button", { name: "B · Equalizzato" })).toBeInViewport({ ratio: 1 });
    expect(await body.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});
