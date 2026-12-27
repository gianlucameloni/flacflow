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
  } finally {
    for (const root of await api.json<{ id: number; path: string }[]>("get", "/api/library/folders")) {
      if (root.path === state.exportFlac) await api.json("delete", `/api/library/folders/${root.id}`);
    }
  }
});
