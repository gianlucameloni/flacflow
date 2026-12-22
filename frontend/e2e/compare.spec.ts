import { expect, test } from "./fixtures";

test("compare: reference folder -> results with Audio and Metadata badges -> Tags tab", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/tools");
  await page.getByRole("link", { name: /^Confronto/ }).click();

  // step 1: three source cards, reference folders selected by default
  const cards = page.getByTestId("cmp-source");
  await expect(page.getByTestId("cmp-source-reference")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("cmp-source-export")).toHaveAttribute("aria-checked", "false");
  await expect(page.getByTestId("cmp-source-upload")).toHaveAttribute("aria-checked", "false");
  await expect(cards.getByRole("radio")).toHaveCount(3);

  // add the reference album
  const browser = page.getByTestId("cmp-browser");
  await browser.getByRole("button").first().click();
  await browser.getByLabel("Seleziona Aria Nova - Spectrum").check();
  await page.getByTestId("cmp-add-selected").click();
  await expect(page.getByTestId("cmp-step-2")).toContainText("01 - Prism.mp3");
  await expect(page.getByTestId("cmp-step-2")).toContainText("97%");

  await expect(page.getByTestId("cmp-run")).toHaveText("Confronta 3 coppie");
  await page.getByTestId("cmp-run").click();

  // results: the Audio and Metadata columns carry badges
  const table = page.getByTestId("cmp-result-table");
  await expect(table).toBeVisible({ timeout: 90_000 });
  await expect(table.getByRole("columnheader", { name: "Audio" })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: "Metadati" })).toBeVisible();
  const rows = table.locator("tbody tr[data-result]");
  await expect(rows).toHaveCount(3);
  for (let i = 0; i < 3; i++) {
    const toggle = rows.nth(i).getByRole("button");
    await toggle.focus();
    await page.keyboard.press("Enter");
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByTestId("cmp-detail")).toBeVisible();
    await page.keyboard.press("Space");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByTestId("cmp-detail")).toHaveCount(0);
    await expect(rows.nth(i).locator("[data-audio]").last()).toBeVisible();
    await expect(rows.nth(i).locator("[data-metadata]")).toBeVisible();
  }
  // an MP3 made by ffmpeg differs from what FlacFlow writes (tags, cover, ID3 version)
  await expect(rows.first().locator("[data-metadata]")).toHaveAttribute("data-metadata", "different");

  // expand a row: the detail has the Tags tab
  await rows.first().click();
  const detail = page.getByTestId("cmp-detail");
  await expect(detail).toBeVisible();
  await detail.getByRole("tab", { name: "Tag" }).click();
  await expect(page.getByTestId("cmp-tags")).toBeVisible();

  // Exercise both labels even when the local encoder produces only one outcome.
  await page.route("**/api/compare/session/report", async (route) => {
    const response = await route.fetch();
    const report = await response.json();
    report.items[0].verdict.audio = "better";
    report.items[1].verdict.audio = "same";
    await route.fulfill({ response, json: report });
  });
  await page.reload();
  await expect(rows.first().locator('[data-audio="better"]')).toHaveText("Più fedele alla sorgente");
  await expect(rows.nth(1).locator('[data-audio="same"]')).toHaveText("Uguale");
});

test("match by sound leaves the decision to the listener", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/tools");
  await page.getByRole("link", { name: /^Confronto/ }).click();
  const browser = page.getByTestId("cmp-browser");
  await browser.getByRole("button").first().click();
  await browser.getByLabel("Seleziona Aria Nova - Spectrum").check();
  await page.getByTestId("cmp-add-selected").click();
  await page.getByRole("button", { name: "Abbina per audio" }).click();
  await expect(page.getByTestId("cmp-step-2")).toContainText(/audio simile|nessun abbinamento audio/);
  await expect(page.getByTestId("cmp-run")).toBeDisabled();
});
