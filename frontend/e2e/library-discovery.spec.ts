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
    await page.goto("/#/settings?tab=system&section=appearance");
    await page.getByLabel("Open the Library on Home instead of Albums").check();
    await page.getByRole("button", { name: "Move Recently added up" }).click();
    await page.getByLabel("Recently added", { exact: true }).uncheck();
    await page.goto("/#/library");
    await page.reload();
    await expect(home).toBeVisible();
    await expect(home.getByText("Recently added")).toHaveCount(0);
    await page.getByRole("button", { name: "Listening statistics", exact: true }).click();
    await expect(page.getByTestId("listening-stats")).toContainText("Shared listening history is off.");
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
      const rows = name === "Tracks" ? page.getByTestId("library-track") : page.getByRole("button", { name: /^Group / });
      await rows.nth(35).scrollIntoViewIfNeeded();
      await expect(rows).toHaveCount(41);
    }
  } finally {
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});
