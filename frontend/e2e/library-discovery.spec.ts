import { checkMobileThemes } from "./mobileThemes";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });

test("Library home uses local albums and preserves navigation and privacy", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Discovery");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    // Fill the shelf so it scrolls even on a wide desktop. Keep the first album playable.
    await page.route("**/api/library/discovery?*", async route => {
      const response = await route.fetch();
      const data = await response.json();
      const extra = Array.from({ length: 11 }, (_, i) => ({ ...data.albums[0], id: 10000 + i, cover: false }));
      data.albums.push(...extra);
      data.recent.push(...extra.map(a => a.id));
      await route.fulfill({ response, json: data });
    });
    const requests: string[] = [];
    page.on("request", r => { if (r.url().includes("/listening?")) requests.push(r.url()); });
    await page.goto("/#/library");
    await expect(page.getByTestId("library-album")).toBeVisible();
    await page.getByRole("button", { name: "Library home" }).click();
    const home = page.getByTestId("library-home");
    await expect(home.getByText("Recently added")).toBeVisible();
    await expect(home.getByText("Still to explore")).toHaveCount(0);
    expect(requests).toEqual([]);
    for (const theme of ["vetro", "archivio", "console", "default"]) {
      await page.evaluate(theme => localStorage.setItem("flacflow.theme", theme), theme);
      await page.reload();
      await page.getByRole("button", { name: "Library home" }).click();
      await expect(home.locator(".discovery-hero")).toBeVisible();
      for (const width of [390, 1280]) {
        await page.setViewportSize({ width, height: 740 });
        const shelf = home.locator('[data-shelf="recent"]');
        await expect(shelf.locator(".discovery-tile")).toHaveCount(12);
        const gap = await shelf.evaluate(row => {
          row.scrollLeft = row.scrollWidth;
          const play = row.querySelector(".discovery-tile:last-child .btn")!;
          return row.getBoundingClientRect().bottom - play.getBoundingClientRect().bottom;
        });
        expect(await shelf.evaluate(row => row.scrollLeft)).toBeGreaterThan(0);
        expect(gap).toBeGreaterThanOrEqual(20);
        await shelf.evaluate(row => { row.scrollLeft = 0; });
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      }
    }
    await home.locator(".discovery-tile button").first().focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("library-detail")).toBeVisible();
    await page.goBack();
    await expect(home).toBeVisible();
    await home.getByRole("button", { name: "Surprise me" }).click();
    await expect(home.getByText("Continue listening")).toBeVisible();
    await page.getByTestId("library-search").fill("Night");
    await expect(page.getByTestId("library-album")).toBeVisible();
    await page.getByRole("button", { name: "Library home", exact: true }).click();
    await home.getByRole("link", { name: "Home and browsing" }).click();
    await page.getByLabel("Open the Library on Home instead of Albums").check();
    await page.getByRole("button", { name: "Move Recently added up" }).click();
    await page.getByLabel("Recently added", { exact: true }).uncheck();
    await page.goto("/#/library");
    await page.reload();
    await expect(home).toBeVisible();
    await expect(home.getByText("Recently added")).toHaveCount(0);
    await page.getByRole("button", { name: "Listening statistics", exact: true }).click();
    await expect(page.getByTestId("listening-stats")).toContainText("Listening history is off.");
    await page.getByRole("button", { name: "Enable listening history…" }).click();
    await expect(page.getByLabel("Save listening history on this server")).not.toBeChecked();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("listening-stats")).toBeVisible();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("Library appends results, retries a failed batch and preserves the selection", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Browse");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    let fail = true;
    await page.route(/\/api\/library\/(albums|tracks|artists\/main_artist|tags\/genre)\?/, async route => {
      const url = new URL(route.request().url());
      const offset = Number(url.searchParams.get("offset"));
      if (fail && offset === 36) {
        fail = false;
        return route.fulfill({ status: 503, json: { detail: "Offline" } });
      }
      url.searchParams.set("offset", "0");
      const response = await route.fetch({ url: url.href });
      const { items } = await response.json();
      const total = url.searchParams.get("q") ? 1 : 41;
      const batch = Array.from({ length: Math.min(total - offset, 36) }, (_, i) => {
        const id = offset + i;
        return { ...items[0], id: id === 40 ? items[0]?.id : 10000 + id, title: "Record " + id, key: String(id), value: "Group " + id };
      });
      return route.fulfill({ response, json: { items: batch, total } });
    });
    await page.setViewportSize({ width: 900, height: 600 });
    await page.goto("/#/library");
    const albums = page.getByTestId("library-album");
    await expect(albums).toHaveCount(36);
    const first = page.getByLabel("Select Record 0", { exact: true });
    await first.check();
    await albums.last().scrollIntoViewIfNeeded();
    await page.getByRole("button", { name: "Retry", exact: true }).click();
    await expect(albums).toHaveCount(41);
    await expect(first).toBeChecked();
    await albums.last().scrollIntoViewIfNeeded();
    const bar = page.getByTestId("library-selection");
    await expect(bar.getByRole("button", { name: "Play selection" })).toBeInViewport();
    const scroll = await page.evaluate(() => window.scrollY);
    await albums.last().click();
    await expect(page.getByTestId("library-detail")).toBeVisible();
    await page.goBack();
    await expect(albums).toHaveCount(41);
    await expect(first).toBeChecked();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeCloseTo(scroll, 0);
    await page.getByTestId("library-search").fill("Night");
    await expect(albums).toHaveCount(1);
    await page.getByTestId("library-search").clear();
    await expect(albums).toHaveCount(41);
    for (const name of ["Tracks", "Artists", "Tags"]) {
      await page.getByRole("button", { name, exact: true }).first().click();
      if (name === "Artists") await page.getByRole("button", { name: "Main artists", exact: true }).click();
      const rows = name === "Tracks" ? page.getByTestId("library-track") : page.getByRole("button", { name: /^Group / });
      await rows.nth(35).scrollIntoViewIfNeeded();
      await expect(rows).toHaveCount(41);
    }
  } finally {
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});

test("Library controls show pointer feedback across views and highlight artist cards in every theme", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Controls");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const audit = async (selector: string) => {
      await page.locator(selector).first().waitFor();
      const controls = page.locator("main :is(button:enabled,summary,select:enabled,a[href],input[type=checkbox]:enabled):visible");
      const missing = await controls.evaluateAll(nodes => nodes.filter(el => getComputedStyle(el).cursor !== "pointer")
        .map(el => el.outerHTML.slice(0, 100)));
      expect(missing).toEqual([]);
    };
    const click = (name: string) => page.getByRole("button", { name, exact: true }).first().click();
    await audit("[data-testid=library-album]");
    await click("Album table");
    await audit("td [data-testid=library-album]");
    await page.getByTestId("library-album").click();
    await audit(".record-title button");
    const row = page.locator(".record-row").first();
    const title = row.locator(".record-title button");
    for (const theme of ["default", "vetro", "archivio", "console"]) {
      await page.evaluate(theme => document.documentElement.setAttribute("data-theme", theme), theme);
      await title.hover();
      await expect(title).toHaveCSS("outline-style", "none");
      await expect(title).toHaveCSS("text-decoration-line", "underline");
      expect(await title.evaluate(el => el.clientWidth < el.parentElement!.clientWidth)).toBe(true);
      await page.keyboard.press("Tab");
      await title.focus();
      await expect(title).toHaveCSS("outline-style", "solid");
      await page.keyboard.press("Tab");
    }
    await title.evaluate(el => el.textContent = "Long track title ".repeat(20));
    const centers = await row.locator(".record-line button svg").evaluateAll(icons =>
      icons.map(icon => { const r = icon.getBoundingClientRect(); return r.y + r.height / 2; }));
    expect(centers.length).toBeGreaterThan(2);
    expect(Math.max(...centers) - Math.min(...centers)).toBeLessThan(1);
    await page.goBack();
    await click("Tracks");
    await audit("[data-testid=library-track]");
    await click("Artists");
    await click("Main artists");
    await audit("section li button.card");
    const card = page.locator("section li button.card").first();
    for (const theme of ["default", "vetro", "archivio", "console"]) {
      await page.evaluate(theme => document.documentElement.setAttribute("data-theme", theme), theme);
      await page.mouse.move(1, 1);
      await card.hover();
      await expect(card).toHaveCSS("outline-style", "none");
      await expect(card.locator(".font-medium")).toHaveCSS("text-decoration-line", "underline");
    }
    await page.mouse.move(1, 1);
    await page.keyboard.press("Tab");
    await card.focus();
    await expect(card).toBeFocused();
    await expect(card).toHaveCSS("outline-style", "solid");
    await click("Tags");
    await audit("[data-testid=library-tag-path]");
    await click("Folders");
    await audit("section[aria-label=Folders]");
    await click("Library home");
    await audit("[data-testid=library-home]");
    await click("Listening statistics");
    await audit("[data-testid=listening-stats]");
    await click("Library statistics");
    await audit("dialog[open]");
  } finally {
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});

test("manage indexed folders and review only missing tracks before forgetting an album", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Review missing");
  const source = path.join(root, "Old");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), source, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const folders = page.getByTestId("library-roots");
    await expect(folders.getByTestId("library-add")).toBeVisible();
    await expect(folders.getByRole("button", { name: "Refresh index" })).toBeVisible();
    const check = folders.getByRole("button", { name: "Check indexed files" });
    await expect(check).toBeVisible();
    const save = page.getByRole("button", { name: "Save view", exact: true });
    const filters = page.getByTestId("library-filters");
    await expect(save).toBeVisible();
    const heading = folders.locator("summary");
    await expect(heading).toHaveText("Indexed folders (1)");
    await heading.hover();
    await expect(heading).toHaveCSS("text-decoration-line", "none");
    await heading.focus();
    await page.keyboard.press("Enter");
    await expect(folders.getByText("Total", { exact: true })).toBeVisible();
    await expect(folders.getByText("6 tracks", { exact: true })).toHaveCount(2);
    await expect(folders.getByText(/^[0-9]+ artists?$/)).toHaveCount(2);
    await checkMobileThemes(page, async () => {
      const row = folders.getByRole("listitem");
      const path = row.getByText(root, { exact: true });
      expect((await path.boundingBox())!.width).toBeGreaterThan((await row.boundingBox())!.width * 0.8);
    });
    await heading.click();
    for (const [theme, scheme] of [
      ["console", "dark"], ["archivio", "light"], ["vetro", "dark"], ["default", "light"], ["default", "dark"],
    ] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await page.evaluate(id => document.documentElement.dataset.theme = id, theme);
      const height = (await filters.boundingBox())!.height;
      await expect.poll(async () => (await save.boundingBox())!.height).toBe(height);
      const toggle = filters.locator("summary").first();
      await toggle.click();
      expect((await save.boundingBox())!.height).toBe(height);
      await toggle.click();
    }
    const card = page.getByTestId("library-album");
    await card.click();
    await expect(page.locator(".record-actions").getByRole("button", { name: "Play next", exact: true })).toHaveText("Play next");
    await page.getByTestId("library-back").click();
    await expect(card).toBeVisible();
    fs.renameSync(source, path.join(root, "New"));
    await page.reload();
    await expect(card).toContainText("Unavailable");
    const review = "Review missing files";
    await card.click();
    await expect(page.getByRole("button", { name: review })).toBeVisible();
    await page.getByTestId("library-back").click();
    await check.click();
    await page.getByRole("button", { name: review }).click();
    await expect(page.getByRole("dialog").last()).toContainText("1_01_Opening.flac");
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    await page.getByLabel("Select Night Signals", { exact: true }).check();
    await page.getByTestId("library-selection").getByRole("button", { name: review }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
    await dialog.getByRole("button", { name: "Remove from index" }).click();
    await expect(card).toHaveCount(0);
    await heading.click();
    await expect(folders).toContainText("0 albums");
    expect(fs.existsSync(path.join(root, "New/1_01_Opening.flac"))).toBe(true);
  } finally {
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});

test.describe("selection above the player", () => {
  test.use({ hasTouch: true });
  test("album and track actions remain reachable while browsing", async ({ api, page, state }) => {
    const root = path.join(state.exportFlac, "Selection");
    fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
    const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
    try {
      await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
      await page.goto("/#/library");
      const folders = page.getByTestId("library-roots");
      await folders.locator("summary").focus();
      await page.keyboard.press("Enter");
      await expect(folders.getByRole("button", { name: "Refresh index" })).toHaveCount(1);
      await folders.locator("summary").tap();
      await page.getByRole("button", { name: "Album table" }).tap();
      await page.getByLabel("Select Night Signals", { exact: true }).check();
      const bar = page.getByTestId("library-selection");
      await bar.getByRole("button", { name: "Play selection" }).tap();
      const player = page.getByTestId("player-bar");
      await expect(player).toBeVisible();
      await bar.getByRole("button", { name: "Clear selection" }).tap();
      await expect(bar).toHaveCount(0);
      await page.getByRole("button", { name: "Tracks", exact: true }).tap();
      await page.getByTestId("library-track").last().getByRole("checkbox").check();
      await checkMobileThemes(page, async () => {
        await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
        await expect(bar.getByRole("button", { name: "Play next" })).toBeInViewport();
        const box = (await bar.boundingBox())!;
        expect(box.y + box.height).toBeLessThanOrEqual((await player.boundingBox())!.y);
        expect(await bar.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
      });
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator(".library-views > summary").tap();
      await expect(page.getByRole("button", { name: "Save view" })).toBeVisible();
    } finally {
      await api.json("delete", "/api/library/folders/" + scan.folder_id);
    }
  });
});

test("dismissing a scan result survives reload and leaves the next scan visible", async ({ page }) => {
  let scan = { scan_id: "one", status: "cancelled", folder_id: 1, files: 0, skipped: 0, albums: 0 };
  await page.route("**/api/library/scan", route => route.fulfill({ json: scan }));
  await page.goto("/#/library");
  const notice = page.getByRole("status").filter({ hasText: "Scan stopped." });
  const close = notice.getByRole("button", { name: "Close" });
  await close.focus();
  await page.keyboard.press("Enter");
  await expect(notice).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("library-add")).toBeVisible();
  await expect(notice).toHaveCount(0);
  scan = { ...scan, scan_id: "two" };
  await page.reload();
  await expect(notice).toBeVisible();
  await close.click();
  await expect(notice).toHaveCount(0);
});
