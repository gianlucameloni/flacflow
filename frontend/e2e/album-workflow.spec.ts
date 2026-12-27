import { expect, test } from "./fixtures";

test("By album resumes the saved draft first and limits the guide and rules to selected albums", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const [first, second] = await api.albums();
  const url = `/api/albums/${second!.id}/normalization`;
  const base = await api.json<{ version: string; review_revision: string }>("get", url);
  await api.json("put", url, {
    version: base.version, revision: base.review_revision,
    decisions: JSON.stringify({ format: 1, step: 2, reference: "none", choices: {}, credits: [], visited: [] }),
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  const next = page.getByTestId("workspace-guide-next");
  await expect(next).toContainText("Riprendi 3/6");
  await expect(next).toHaveAttribute("href", new RegExp(`/album/${second!.id}\\?.*review=normalize`));
  const row = page.locator(`tr[data-album-id="${first!.id}"]`);
  await expect(row.getByTestId("workspace-manual-row")).toHaveAttribute("href", new RegExp(`/album/${first!.id}$`));
  await row.getByRole("checkbox").check();
  await expect(next).toHaveAttribute("href", new RegExp(`/album/${first!.id}\\?.*review=normalize`));
  await expect(page.getByTestId("go-export")).toHaveCount(0);
  await page.getByTestId("workspace-guide-menu").press("ArrowDown");
  await expect(page.getByRole("menuitem")).toHaveCount(2);
  const preview = page.waitForRequest("**/api/pipeline/preview");
  await page.getByTestId("run-pipeline").click();
  expect((await preview).postDataJSON().album_ids).toEqual([first!.id]);
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await next.click();
  await expect(page).toHaveURL(new RegExp(`/album/${first!.id}\\?.*review=normalize`));
  expect(await page.evaluate(() => JSON.parse(sessionStorage.getItem("ff-normalize-order")!).ids)).toEqual([first!.id]);
});

test("the guide separates the album identity from the action and queue count", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const [first, second] = await api.albums();
  const name = "碧い家で僕ら暮らす ".repeat(9).trim();
  const artist = "RADWIMPS, Kazuma Jinnouchi, Toko Miura";
  await page.route("**/api/albums", async route => {
    const response = await route.fetch();
    const albums = await response.json();
    Object.assign(albums[0], { name, artist, year: "2022" });
    Object.assign(albums[1], { name: "Loop Lullaby", artist: "Daijiro Nakagawa", year: null });
    await route.fulfill({ response, json: albums });
  });
  await page.goto("/#/");
  const guide = page.getByTestId("workspace-guide-next");
  const badge = guide.getByTestId("guide-album-badge");
  await expect(guide).toHaveAttribute("href", new RegExp(`/album/${first!.id}\\?`));
  await expect(badge).toHaveAttribute("title", [name, artist, "2022"].join(" · "));
  await expect(badge).toContainText(name);
  await expect(badge).toContainText(artist);
  await expect(badge).toContainText("2022");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.getByTestId("workspace-guide-menu")).toBeInViewport();
    expect(await guide.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await page.locator(`tr[data-album-id="${second!.id}"]`).getByRole("checkbox").check();
  await expect(badge).toHaveAttribute("title", "Loop Lullaby · Daijiro Nakagawa");
  await expect(badge).not.toContainText("2022");
});

test("next step and manual actions are centered in separate columns", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/");
  const row = page.locator("tr[data-album-id]").first();
  await expect(row).toBeVisible();
  for (const [index, id] of [[6, "workspace-guide-row"], [7, "workspace-manual-row"]] as const) {
    const header = await page.locator("table:has(tr[data-album-id]) thead th").nth(index).boundingBox();
    const link = await row.locator("td").nth(index).getByTestId(id).boundingBox();
    expect(Math.abs(header!.x + header!.width / 2 - link!.x - link!.width / 2)).toBeLessThan(1);
  }
});

test("returning from an album restores the visible row in the workspace", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.setViewportSize({ width: 1250, height: 420 });
  await page.goto("/#/");
  const row = page.locator("tr[data-album-id]").nth(2);
  await row.evaluate(el => el.scrollIntoView({ block: "center" }));
  const top = await row.evaluate(el => el.getBoundingClientRect().top);
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  await row.getByTestId("workspace-manual-row").click();
  await page.getByTestId("album-header").locator("nav").first().getByRole("link").click();
  await expect.poll(() => row.evaluate((el, expected) => Math.abs(el.getBoundingClientRect().top - expected), top)).toBeLessThan(2);
});

test("Next album skips an earlier normalization even when the guide starts out of order", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti");
  const [first, second, third] = await api.albums();
  const url = `/api/albums/${second!.id}`;
  const base = await api.json<{ version: string; review_revision: string }>("get", url + "/normalization");
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  await api.json("post", url + "/metadata-review/apply", {
    revision: base.review_revision, draft_version: base.version,
    local_edits: [{ tag: "DATE", value: "2023", source: "manual", track_ids: tracks.map(t => t.id) }],
  });

  await page.goto(`/#/album/${first!.id}?review=normalize`);
  const next = page.getByTestId("norm-next");
  await expect(page.getByTestId("norm-include-rules")).toBeChecked();
  for (let step = 0; step < 4; step++) await next.click();
  await expect(page.getByTestId("norm-matrix")).toBeVisible();
  await next.click();
  await page.getByTestId("norm-confirm-ok").click();
  await page.getByRole("button", { name: /Next album/ }).click();
  await expect(page).toHaveURL(new RegExp(`/album/${third!.id}\\?.*review=normalize`));
  await expect(page.getByTestId("normalization")).toBeVisible();
});
