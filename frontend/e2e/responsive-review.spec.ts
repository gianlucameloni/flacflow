import { expect, test } from "./fixtures";

test("the crop preview and drag use the rendered image scale", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("panel-toggle").click();
  await page.getByTestId("crop-open").click();
  await page.getByTestId("crop-size").fill("300");
  const selection = page.getByTestId("crop-selection");
  const photo = page.getByTestId("crop-dialog").locator("img");
  for (const width of [320, 580, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const image = (await photo.boundingBox())!;
    const box = (await selection.boundingBox())!;
    expect(image.width).toBeCloseTo(image.height, 0);
    expect(box.width).toBeCloseTo(image.width / 2, 0);
    expect(box.x - image.x).toBeCloseTo(image.width / 4, 0);
    expect(box.y - image.y).toBeCloseTo(image.height / 4, 0);
  }
  const image = (await photo.boundingBox())!;
  await page.mouse.move(image.x + image.width / 2, image.y + image.height / 2);
  await page.mouse.down();
  await page.mouse.move(image.x + image.width * 2 / 3, image.y + image.height / 2);
  await page.mouse.up();
  const request = page.waitForRequest("**/api/tracks/pictures/crop");
  await page.getByTestId("crop-apply").click();
  expect((await request).postDataJSON()).toMatchObject({ x: 250, y: 150, size: 300 });
  await expect(selection).toBeHidden();
});

test("coverage segments are visible and the row and online lookup have separate targets", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/?coverage=1");
  const row = page.locator('[data-testid="coverage-row"][data-tag="ALBUMARTIST"]');
  const fill = page.locator('[data-testid="coverage-fill"][data-tag="ALBUMARTIST"]');
  await expect(fill).toBeVisible();
  for (const width of [320, 390, 480, 580, 844, 1280]) {
    await page.setViewportSize({ width, height: 780 });
    await expect(row.getByRole("img").locator("div").first()).toBeVisible();
    await expect(row.getByRole("img").locator("div").last()).toBeVisible();
    const a = (await row.boundingBox())!;
    const b = (await fill.boundingBox())!;
    expect(a.x + a.width <= b.x || a.y + a.height <= b.y).toBeTruthy();
    expect(await row.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test("blocked album names wrap in export and in the review header", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const album = (await api.albums())[0]!;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`);
  const title = "Orchestra_Sinfonica_Nazionale_Concerto_di_Capodanno_2026_Remastered_High_Resolution_Audio_192kHz_24bit";
  await api.json("post", "/api/tracks/edit", { items: tracks.map(track => ({
    track_id: track.id, ops: [{ op: "set", key: "ALBUM", values: [title] }],
  })) });
  await page.goto("/#/export");
  await expect(page.getByTestId("error-album").first()).toContainText(title);
  for (const width of [360, 375, 390, 580, 667]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(page.getByTestId("export-without-blocked")).toBeVisible();
    expect(await page.getByTestId("plan-header").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/#/album/${album.id}?review=artists`);
  const panel = page.getByTestId("review-panel");
  await expect(panel.locator("h2")).toHaveText(title);
  expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});

test("rules keep the provider label whole and the actions reachable with enlarged text", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/#/");
  await page.getByTestId("workspace-guide-menu").click();
  await page.getByTestId("run-pipeline").click();
  const dialog = page.getByTestId("pipeline-dialog");
  await expect(dialog.getByTestId("pipeline-total")).toBeVisible();
  const label = dialog.getByText("Provider", { exact: true }).first();
  expect(await label.evaluate(el => el.clientHeight)).toBeLessThanOrEqual(20);
  await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
  for (const name of ["Applica", "Annulla"]) {
    const button = dialog.getByRole("button", { name, exact: true });
    await expect(button).toBeInViewport({ ratio: 1 });
  }
});

test("links to a different review tab keep the current album draft", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = `/#/album/${album!.id}?review=`;
  await page.goto(url + "artists");
  await page.getByTestId("album-artists").getByRole("checkbox", { name: /latini/ }).check();
  const variant = page.getByTestId("credit-variant").first();
  await variant.fill("Artist draft");
  await page.goto(url + "cover");
  await expect(page.getByTestId("review-art")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("album-artists")).toBeHidden();
  await page.goto(url + "artists");
  await expect(variant).toBeVisible();
  await expect(variant).toHaveValue("Artist draft");
});
