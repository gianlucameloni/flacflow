import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test("catalog groups by artist, sorts, filters, and opens multi-album selection across artists", async ({ page }) => {
  await page.goto("/#/");
  await expect(page.getByTestId("catalog-view")).toBeVisible();

  // Artist groups are shown with albums inside and no per-row Open buttons
  const groups = page.getByTestId("catalog-group");
  await expect(groups.first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Apri come workspace" })).toHaveCount(0);

  // Reverse artist sort flips group order
  const firstBefore = await groups.first().getAttribute("data-group-label");
  await page.getByTestId("catalog-sort-dir").click();
  const firstAfter = await groups.first().getAttribute("data-group-label");
  expect(firstAfter).not.toBe(firstBefore);
  await page.getByTestId("catalog-sort-dir").click();

  // Format filter isolates lossy albums
  await page.getByTestId("format-filter-lossy").click();
  await expect(page.getByTestId("catalog-album").filter({ hasText: "Paper Boats" })).toBeVisible();
  await expect(page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]')).toHaveCount(0);
  await page.getByTestId("format-filter-all").click();

  // Select two albums from different artists -> shared sticky selection bar -> open together
  await page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]').click();
  await page.getByTestId("catalog-album").filter({ hasText: "Tidal Maps" }).click();
  const bar = page.getByTestId("selection-bar");
  await expect(bar).toBeVisible();
  await page.evaluate(() => document.documentElement.style.setProperty("--player-h", "48px"));
  expect(await bar.evaluate(el => el.getBoundingClientRect().bottom <= innerHeight - 48)).toBe(true);
  await page.evaluate(() => document.documentElement.style.removeProperty("--player-h"));
  await expect(bar.getByTestId("open-selected")).toContainText("2");

  // Selection persists when switching to Filesystem and shows indeterminate state on parent folders
  await page.getByRole("tab", { name: "Filesystem" }).click();
  await expect(page.getByTestId("browse-source")).toBeVisible();
  await expect(page.getByTestId("fs-folder-entry").filter({ hasText: "Acquisti" })).toContainText("2 selezionati dentro");

  // Open the combined multi-artist workspace
  await bar.getByTestId("open-selected").click();
  await expect(page.getByTestId("ws-source")).toHaveText("2 cartelle selezionate");
  await expect(page.locator("tr[data-album-id]").filter({ hasText: "Spectrum" })).toBeVisible();
  await expect(page.locator("tr[data-album-id]").filter({ hasText: "Tidal Maps" })).toBeVisible();
});

test("standalone CUE/ZIP section is mutually exclusive with folder selection and triage works", async ({
  page,
  api,
  state,
}) => {
  const dir = fs.mkdtempSync(path.join(state.source, "CueSolo "));
  const image = path.join(dir, "image.flac");
  const sheet = path.join(dir, "solo.cue");
  try {
    execFileSync("ffmpeg", [
      "-loglevel",
      "error",
      "-f",
      "lavfi",
      "-i",
      "sine=frequency=440:sample_rate=44100:duration=1",
      "-ac",
      "2",
      "-sample_fmt",
      "s16",
      image,
    ]);
    fs.writeFileSync(
      sheet,
      'PERFORMER "Solo Artist"\nTITLE "Solo Cue"\nFILE "image.flac" WAVE\n  TRACK 01 AUDIO\n    TITLE "Track 1"\n    INDEX 01 00:00:00\n',
    );

    await page.goto("/#/");
    const standalone = page.getByTestId("catalog-standalone");
    await expect(standalone).toBeVisible();
    const cueRow = standalone.getByTestId("standalone-cue").filter({ hasText: "Solo Cue" });
    await expect(cueRow).toBeVisible();

    // Selecting an album folder disables standalone selection
    await page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]').click();
    await expect(cueRow.locator('input[type="radio"]')).toBeDisabled();

    // Deferring the selected album hides it from active and shows it under held
    await page.getByTestId("selection-bar").getByRole("button", { name: "Rimanda" }).click();
    await expect(page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]')).toHaveCount(0);
    await page.getByTestId("status-filter-held").click();
    await expect(page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]')).toBeVisible();

    // Restore back to active
    await page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]').click();
    await page.getByTestId("selection-bar").getByRole("button", { name: "Ripristina negli acquisti" }).click();
    await page.getByTestId("status-filter-active").click();
    await expect(page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]')).toBeVisible();

    // Now with no folder selected, the standalone CUE can be selected and opened
    await expect(cueRow.locator('input[type="radio"]')).toBeEnabled();
    await cueRow.click();
    await expect(page.getByTestId("catalog-toggle-selection").getByRole("checkbox")).toBeDisabled();
    await page.getByTestId("open-selected").click();
    await expect(page.getByTestId("cue-badge")).toBeVisible();
    await expect(page.getByRole("link", { name: "Solo Cue", exact: true })).toBeVisible();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("the picker exposes and clears an existing manual purchase queue", async ({ api, page, state }) => {
  const paths = ["Queued One", "Queued Two"];
  const album = path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum");
  const sample = fs.readdirSync(album).find((name) => name.endsWith(".flac"))!;
  const old = new Date(Date.now() - 120_000);
  try {
    for (const name of paths) {
      const folder = path.join(state.source, name);
      fs.mkdirSync(folder);
      const track = path.join(folder, "01.flac");
      fs.copyFileSync(path.join(album, sample), track);
      fs.utimesSync(track, old, old);
      fs.utimesSync(folder, old, old);
    }
    await api.json("post", "/api/purchases/check");
    await api.json("post", "/api/purchases/queue", { paths, action: "add" });
    await page.goto("/#/");
    const queue = page.getByTestId("manual-purchase-queue");
    await expect(queue).toContainText("Queued One");
    await queue.getByRole("button", { name: "Svuota coda" }).click();
    await expect(queue).toHaveCount(0);
    expect((await api.json<{ queue: string[] }>("get", "/api/purchases")).queue).toEqual([]);
  } finally {
    await api.json("post", "/api/purchases/queue", { paths, action: "remove" });
    for (const name of paths) fs.rmSync(path.join(state.source, name), { recursive: true, force: true });
  }
});

test("album actions and opening an album do not download the full track grid", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const grids: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/api/tracks") grids.push(request.url());
  });
  await page.goto("/#/");
  const row = page.locator("tr[data-album-id]").first();
  await row.getByRole("checkbox").check();
  await expect(page.getByTestId("tools-button")).toBeEnabled();
  await row.getByTestId("workspace-manual-row").click();
  await expect(page.getByText("Info album", { exact: true }).first()).toBeVisible();
  expect(grids).toEqual([]);
});

test("artist initials combine with other filters and preserve hidden selections", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.setViewportSize({ width: 1591, height: 900 });
  // The demo collection lives under a single folder and has no indexed genres.
  await page.route("**/api/source/catalog?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.genres = ["Ambient", "Rock"];
    for (const album of data.albums) {
      const match = album.path.includes("Spectrum");
      album.genres = [match ? "Ambient" : "Rock"];
      album.store = match ? "HDtracks" : "Other";
    }
    await route.fulfill({ response, json: data });
  });
  await page.goto("/#/");
  const group = page.getByTestId("catalog-group-by");
  const sort = page.getByTestId("catalog-sort-by");
  const artist = page.getByTestId("artist-filter");
  const spectrum = page.locator('[data-album-path="Acquisti/HDtracks/Aria Nova - Spectrum"]');
  const tidal = page.getByTestId("catalog-album").filter({ hasText: "Tidal Maps" });
  await expect(spectrum).toBeVisible();
  for (const label of ["Group by", "Sort by"]) {
    expect(await page.getByText(label, { exact: true }).evaluate(el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight))).toBe(true);
  }
  expect((await artist.boundingBox())?.y).toBe((await group.boundingBox())?.y);
  await spectrum.click();
  await artist.click();
  const panel = page.getByRole("dialog", { name: "Artist A–Z" });
  const letter = (name: string) => panel.getByRole("checkbox", { name, exact: true });
  await letter("G").check();
  await expect(spectrum).toHaveCount(0);
  await expect(tidal).toBeVisible();
  await expect(page.getByTestId("selection-summary")).toContainText("1");
  await letter("A").check();
  await expect(spectrum).toBeVisible();
  await expect(tidal).toBeVisible();
  await expect(letter("Z")).toBeDisabled();
  await panel.getByText("Select all").click();
  await expect(letter("L")).toBeChecked();
  await panel.getByText("Clear").click();
  await expect(letter("A")).not.toBeChecked();
  await page.keyboard.press("Escape");
  for (const [id, title] of [["genre", "Genres"], ["store", "Folders"], ["year", "Years"], ["codec", "Codecs"]]) {
    const trigger = page.getByTestId(id + "-filter");
    await trigger.click();
    const dialog = page.getByRole("dialog", { name: title, exact: true });
    const boxes = dialog.getByRole("checkbox");
    await boxes.first().check();
    if (id === "genre" || id === "store") {
      await expect(spectrum).toBeVisible();
      await expect(tidal).toHaveCount(0);
    }
    await boxes.nth(1).check();
    await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(2);
    await dialog.getByText("Select all").click();
    await expect(dialog.getByRole("checkbox", { checked: false })).toHaveCount(0);
    await dialog.getByText("Clear").click();
    await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(0);
    if (id === "year") await dialog.getByRole("checkbox", { name: "2024" }).check();
    if (id === "codec") await dialog.getByRole("checkbox", { name: "FLAC", exact: true }).check();
    await page.keyboard.press("Escape");
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
  }
  await expect(spectrum).toBeVisible();
  await expect(page.getByTestId("catalog-album").filter({ hasText: "Paper Boats" })).toHaveCount(0);
  await page.setViewportSize({ width: 375, height: 760 });
  await expect(sort).toBeVisible();
  await group.scrollIntoViewIfNeeded();
  expect((await group.boundingBox())?.y).toBe((await sort.boundingBox())?.y);
  await expect(page.getByTestId("catalog-sort-dir")).toBeInViewport();
  await expect(page.getByText("Group by", { exact: true })).toBeVisible();
  await expect(page.getByText("Sort by", { exact: true })).toBeVisible();
});

test("select all follows filtered albums across collapsed groups, initials and flat mode", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.goto("/#/");
  const toggle = page.getByTestId("catalog-toggle-selection").getByRole("checkbox");
  const summary = page.getByTestId("selection-summary");
  const artist = page.getByTestId("artist-filter");
  const choose = async (...letters: string[]) => {
    await artist.click();
    const panel = page.getByRole("dialog", { name: "Artist A–Z" });
    for (const name of letters) await panel.getByRole("checkbox", { name, exact: true }).click();
    await page.keyboard.press("Escape");
  };
  await choose("A", "G");
  await expect(toggle).toHaveAccessibleName("Select all (2)");
  await page.getByTestId("catalog-album").filter({ hasText: "Tidal Maps" }).click();
  await expect(toggle).toBeChecked({ indeterminate: true });
  await expect(toggle).toHaveAccessibleName("Select all (1/2)");
  await page.getByTestId("catalog-toggle-groups").click();
  await expect(page.getByTestId("catalog-album")).toHaveCount(0);
  await toggle.click();
  await expect(toggle).toHaveAccessibleName("Deselect all (2)");
  await expect(summary).toContainText("2 items selected");
  await choose("A", "G", "L");
  await expect(toggle).not.toBeChecked();
  await page.getByTestId("catalog-group-by").selectOption("none");
  await toggle.check();
  await expect(summary).toContainText("3 items selected");
  await choose("L");
  await page.getByTestId("catalog-search").fill("Spectrum");
  await expect(toggle).toHaveAccessibleName("Deselect all (1)");
  await toggle.uncheck();
  await expect(summary).toContainText("2 items selected");
  await page.getByTestId("catalog-search").fill("no matching album xyz");
  await expect(toggle).toHaveCount(0);
  await page.getByTestId("catalog-search").clear();
  await toggle.click();
  await toggle.click();
  await expect(page.getByTestId("selection-bar")).toHaveCount(0);
});

test("bulk deselection leaves a parent selected in Filesystem intact", async ({ page }) => {
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Filesystem" }).click();
  await page.getByTestId("fs-folder-entry").filter({ hasText: "Acquisti" }).getByRole("checkbox").check();
  await page.getByRole("tab", { name: /Catalogo/ }).click();
  await page.getByTestId("catalog-search").fill("Spectrum");
  const toggle = page.getByTestId("catalog-toggle-selection").getByRole("checkbox");
  await expect(toggle).toBeChecked();
  await expect(toggle).toBeDisabled();
});

test("an older incremental response cannot replace a manual refresh or hide its selection", async ({ api, page, state }) => {
  await api.json("get", "/api/source/catalog?refresh=true");
  const dir = fs.mkdtempSync(path.join(state.source, "new-purchase-"));
  const row = page.locator(`[data-album-path="${path.basename(dir)}"]`);
  let release!: () => void;
  let fetched!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const ready = new Promise<void>((resolve) => { fetched = resolve; });
  await page.route("**/source/catalog?incremental=true", async route => {
    const response = await route.fetch();
    fetched();
    await gate;
    await route.fulfill({ response });
  }, { times: 1 });
  try {
    await page.goto("/#/");
    await ready;
    await page.getByTestId("catalog-album").first().waitFor();
    fs.cpSync(path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum"), dir, { recursive: true });
    await page.getByTestId("purchases-check").click();
    await row.click();
    const delivered = page.waitForResponse(r => r.url().endsWith("catalog?incremental=true"));
    release();
    await (await delivered).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(row).toBeVisible();
    await expect(page.getByTestId("open-selected")).toBeEnabled();
  } finally {
    release();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("Check now stays visible in the jobs bar until the catalog returns", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  let checking = false;
  await page.route("**/api/source/catalog?refresh=true", async route => {
    checking = true;
    await gate;
    checking = false;
    await route.continue();
  });
  await page.route("**/api/purchases/check", route => route.fulfill({
    json: checking ? { phase: "albums", done: 3, total: 4 } : null,
  }));
  await page.goto("/#/");
  const button = page.getByTestId("purchases-check");
  const job = page.getByTestId("job-purchase-check");
  try {
    await button.press("Enter");
    await expect(button).toBeDisabled();
    await expect(job.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "75");
    await expect(job).toContainText("3/4");
    await expect(page.getByTestId("source-picker").getByRole("status")).toHaveCount(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(job).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  } finally {
    release();
  }
  await expect(button).toBeEnabled();
  await expect(job).toBeHidden();
});

test("the jobs bar reports the first catalog scan and later refreshes stay silent", async ({ api, page }) => {
  const catalog = await api.json("get", "/api/source/catalog?refresh=true");
  const gates: (() => void)[] = [];
  await page.route("**/api/source/catalog?preview=true", route => route.fulfill({ json: catalog }));
  await page.route("**/api/source/catalog?incremental=true", async route => {
    await new Promise<void>(resolve => { gates.push(resolve); });
    await route.fulfill({ json: catalog });
  });
  await page.clock.install();
  await page.goto("/#/");
  const job = page.getByTestId("job-source-catalog");
  const inline = page.getByTestId("source-picker").getByRole("status");
  try {
    await expect(page.getByTestId("catalog-album").first()).toBeVisible();
    await expect(job).toBeVisible();
    await expect(inline).toHaveCount(0);
    const started = gates.length;
    for (const open of gates) open();
    await expect(job).toBeHidden();
    await page.clock.runFor(61_000);
    await expect.poll(() => gates.length).toBeGreaterThan(started);
    await expect(job).toBeHidden();
    await expect(inline).toHaveCount(0);
  } finally {
    for (const open of gates) open();
  }
});
