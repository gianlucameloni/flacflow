import { checkMobileThemes } from "./mobileThemes";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test.use({ locale: "en-US", hasTouch: true, reducedMotion: "reduce" });

test("similar artists separate local copies, wait for consent and support cancellation", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Qobuz/Yuki/Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  try {
    await page.goto("/#/");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByTestId("library-add").click();
    const picker = page.getByTestId("folder-picker");
    await picker.getByRole("button", { name: state.exportFlac, exact: true }).click();
    await picker.getByRole("button", { name: "Choose this folder" }).click();
    const card = page.getByTestId("library-album");
    await expect(card).toContainText("Night Signals");
    let allow!: () => void;
    const ready = new Promise<void>(resolve => { allow = resolve; });
    await page.route("**/api/lastfm", async route => {
      await ready;
      await route.fulfill({ json: { api_key: "setting", suggestions: true } });
    });
    let count = 0;
    const local = { id: 1, title: "Signals", formats: ["FLAC"], cover: true, edition: "2025" };
    await page.route("**/api/library/artists/similar?*", async route => {
      expect(route.request().url()).toContain("use_lastfm=true");
      if (++count === 1) return route.abort();
      await route.fulfill({ json: { matched: true, partial: false, lastfm: null, items:
        ["Slowdive", "Low", "Beach House", "Broadcast", "The Jesus and Mary Chain"].map((artist, i) => ({
          artist, id: String(i), album: "", detail: i === 1 ? "American indie rock band" : "", basis: "artist",
          sources: i % 2 ? ["listenbrainz", "lastfm"] : ["listenbrainz"],
          local: i === 1 ? [local] : i === 3 ? [local, { ...local, id: 2, title: "Tender Buttons" }] : [],
        })) } });
    });
    await page.route("**/api/library/similar/**", route => route.fulfill({ json: { qobuz: "https://play.qobuz.com/artist/1" } }));
    await page.getByRole("button", { name: "Artists", exact: true }).click();
    await page.getByRole("button", { name: "Main artists", exact: true }).click();
    await page.getByRole("button", { name: /^Yuki Tanaka/ }).click();
    const s = page.getByTestId("similar-artists");
    const find = s.getByRole("button", { name: "Find similar artists" });
    await expect(s).toBeVisible();
    await expect(find).toHaveCount(0);
    allow();
    await expect(s).toContainText("Artist names also go to Last.fm");
    await find.tap();
    await expect(s.getByRole("alert")).toBeVisible();
    await find.press("Enter");
    await expect(s.getByRole("heading").first()).toBeFocused();
    await expect(s.getByRole("heading", { name: "In your library · 2" })).toBeVisible();
    await expect(s.getByRole("heading", { name: "Discover · 3" })).toBeVisible();
    await expect(s.getByRole("link", { name: "Open in library" })).toHaveAttribute("href", /library\/album\/1/);
    await expect(s.getByRole("link", { name: /on Qobuz/ })).toHaveCount(3);
    await s.locator("summary").click();
    await expect(s.getByRole("link", { name: /Tender Buttons/ })).toBeVisible();
    await s.locator("summary").click();
    await page.setViewportSize({ width: 375, height: 812 });
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    expect(await s.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await s.getByRole("heading").first().press("Escape");
    await expect(find).toBeFocused();
    let finish!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    await page.route("**/api/library/artists/similar?*", async route => {
      await pending;
      await route.abort().catch(() => {});
    });
    await find.click();
    await s.getByRole("button", { name: "Cancel" }).click();
    finish();
    await expect(find).toBeFocused();
    await expect(page.getByTestId("toast")).toHaveCount(0);
  } finally {
    for (const root of await api.json<{ id: number; path: string }[]>("get", "/api/library/folders")) {
      if (root.path === state.exportFlac) await api.json("delete", `/api/library/folders/${root.id}`);
    }
  }
});

test("album suggestions survive a failed retry and stop quietly on navigation", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Similar albums");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  await api.json("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.route("**/api/lastfm", r => r.fulfill({ json: { api_key: "setting", suggestions: true } }));
    await page.route("**/api/library/similar/**", r => r.fulfill({ json: {} }));
    let count = 0;
    let finish!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    await page.route("**/api/library/albums/*/similar?*", async r => {
      expect(r.request().url()).toContain("use_lastfm=true");
      if (++count === 1) return r.fulfill({ json: {
        matched: true, partial: true, listenbrainz: "timeout", lastfm: null,
        items: [{ id: null, artist: "Example", album: "Another", sources: ["lastfm"], basis: "popular", local: [], detail: "" }],
      } });
      if (count === 2) return r.fulfill({ json: {
        matched: true, partial: true, musicbrainz: "unavailable", lastfm: "rate_limit", items: [],
      } });
      await pending;
      await r.abort().catch(() => {});
    });
    await page.goto("/#/library");
    await page.getByTestId("library-album").first().click();
    await page.getByTestId("record-similar").tap();
    const s = page.getByTestId("similar-albums");
    await s.getByRole("button", { name: "Find similar albums" }).tap();
    await expect(s).toContainText("ListenBrainz took too long");
    const retry = s.getByRole("button", { name: "Retry" });
    await retry.press("Enter");
    await expect(s).toContainText("Could not reach MusicBrainz");
    await expect(s).toContainText("Last.fm is limiting requests");
    await expect(s).toContainText("Showing the previous results");
    await expect(s).toContainText("Another");
    await checkMobileThemes(page, async () => {
      expect(await s.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    for (const leave of [false, true]) {
      const request = page.waitForRequest(/albums\/\d+\/similar/);
      await retry.click();
      await request;
      await expect(s).toContainText("Another");
      if (leave) await page.getByRole("link", { name: "Library", exact: true }).click();
      else await s.getByRole("button", { name: "Cancel" }).click();
      if (leave) await expect(page.getByTestId("library-album").first()).toBeVisible();
      else await expect(retry).toBeVisible();
      await expect(page.getByTestId("toast")).toHaveCount(0);
    }
    finish();
  } finally {
    for (const folder of await api.json<{ id: number; path: string }[]>("get", "/api/library/folders")) {
      if (folder.path === root) await api.json("delete", "/api/library/folders/" + folder.id);
    }
  }
});
