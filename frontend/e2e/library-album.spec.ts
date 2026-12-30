import { checkMobileThemes } from "./mobileThemes";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });

test("album page inspects actual tags, keeps the selected track address and returns to filtered results", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Album detail");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const first = path.join(root, "1_01_Opening.flac");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c", [
    "import sys, pathlib",
    "from mutagen.flac import FLAC",
    "for i, path in enumerate(sorted(pathlib.Path(sys.argv[1]).glob('*.flac'))):",
    "    track = FLAC(path)",
    "    track['DISCNUMBER'] = str(1 + i // 3)",
    "    track['TRACKNUMBER'] = str(i % 3 + 1)",
    "    track['ALBUMARTIST'] = ['Alan Sparhawk', 'Trampled by Turtles']",
    "    track['ARTIST'] = ['Guest', 'AC/DC', 'Duo, Inc.'] if i == 2 else 'Yuki'",
    "    track['MASTERINGENGINEER'] = ['Duo, Inc.', '山田']",
    "    if i < 4: track['CHOIR'] = ['First choir', 'Second choir'] if i else ['First choir']",
    "    if i == 0: track['MIXER'] = ['Lee', 'Mori']",
    "    track['GENRE'] = 'Pop' if i else 'Jazz'",
    "    if i: track['LABEL'] = 'Label A'",
    "    else:",
    "        if 'LABEL' in track: del track['LABEL']",
    "        track['MY_RATING'] = '5'",
    "        track['ARTISTS'] = ['Yuki', 'Guest, Inc.']",
    "    track.save()",
  ].join("\n"), root], { cwd: path.resolve(import.meta.dirname, "../..") });
  fs.writeFileSync(path.join(root, "Booklet.pdf"), "sample");
  const original = fs.readFileSync(first);
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    let reads = 0;
    page.on("request", r => { if (/library\/albums\/\d+\/metadata/.test(r.url())) reads++; });
    await page.goto("/#/library");
    await page.getByTestId("library-search").fill("Opening");
    const album = page.getByTestId("library-album");
    await expect(album).toContainText("1 of 6 tracks match");
    await album.click();
    const detail = page.getByTestId("library-detail");
    await expect(detail).toContainText("Disc 2");
    await expect(detail.locator("h2 a")).toHaveText(["Alan Sparhawk", "Trampled by Turtles"]);
    await expect(detail.locator(".record-title").filter({ hasText: "Guest" }).locator("a")).toHaveText(["Guest", "AC/DC", "Duo, Inc."]);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(detail.locator(".record-facts")).toContainText("Genres");
    await expect(detail.locator(".record-facts")).not.toContainText("Label A");
    await expect(detail.getByTestId("publication-details")).toHaveCount(0);
    await page.getByTestId("record-tracks").press("End");
    await expect(page.getByTestId("record-similar")).toHaveAttribute("aria-selected", "true");
    expect(reads).toBe(0);
    await page.getByTestId("record-metadata").click();
    await expect(detail.getByTestId("publication-details")).toContainText("Label A");
    await expect(detail).toContainText("MY_RATING");
    const credits = detail.getByTestId("release-credits");
    await credits.locator("summary").first().click();
    await expect(credits.getByText("Duo, Inc.", { exact: true })).toBeVisible();
    await expect(credits.getByText("山田", { exact: true })).toBeVisible();
    await expect(credits.locator("summary").filter({ hasText: "Mori" })).toContainText("1 track");
    await credits.locator("summary").first().click();
    const category = detail.getByRole("combobox", { name: "Category" });
    const choir = detail.locator(".record-field summary").filter({ hasText: "CHOIR" });
    await category.selectOption("artistic");
    await detail.getByRole("button", { name: "Partial", exact: true }).click();
    await expect(choir).toContainText("4/6");
    await checkMobileThemes(page, async () => {
      await expect(choir).toBeVisible();
      const value = choir.getByText("2 distinct values");
      expect(await value.evaluate(el => el.getBoundingClientRect().width)).toBeGreaterThan(120);
    });
    await category.selectOption("custom");
    await expect(choir).toHaveCount(0);
    await expect(detail.locator(".record-field")).toContainText(["MY_RATING"]);
    await category.selectOption("all");
    await detail.getByRole("button", { name: "Issues", exact: true }).click();
    await expect(choir).toHaveCount(0);
    await expect(detail.locator(".record-field summary").filter({hasText:"GENRE"})).toContainText("Album values differ");
    await detail.getByRole("button", { name: "Notes", exact: true }).click();
    await expect(detail.locator(".record-field summary").filter({hasText:"LABEL"})).toContainText("Recommended tag missing");
    await detail.locator("summary").filter({hasText:"LABEL"}).click();
    await expect(detail).toContainText("Missing");
    await detail.getByRole("button", { name: "Matrix" }).click();
    await expect(detail.locator("td.record-warn")).toHaveCount(1);
    await expect(detail.locator('td [aria-label="Recommended tag missing"]')).toHaveCount(1);
    await checkMobileThemes(page, async () => {
      await expect(detail.getByRole("button", { name: /Jazz/ })).toBeVisible();
    });
    await detail.getByRole("button", { name: /Jazz/ }).click();
    const panel = page.getByTestId("library-track-panel");
    await expect(panel).toContainText("Guest, Inc.");
    await panel.getByTestId("release-credits").locator("summary").first().click();
    await expect(panel.getByTestId("release-credits")).toContainText("Mastering engineer");
    await expect(page).toHaveURL(/library\/album\/\d+\?.*track=\d+/);
    await page.reload();
    await expect(panel).toContainText("MY_RATING");
    await panel.getByRole("button", { name: "Next track" }).click();
    await expect(panel).not.toContainText("MY_RATING");
    await panel.getByRole("button", { name: "Close" }).click();
    await page.getByTestId("record-files").click();
    await expect(detail).toContainText("Booklet.pdf");
    await page.getByTestId("library-back").click();
    await expect(page.getByTestId("library-search")).toHaveValue("Opening");
    await page.getByRole("button", { name: "Tracks", exact: true }).click();
    await page.getByTestId("library-track").getByRole("button", { name: "Open album" }).click();
    await expect(panel).toContainText("Opening");
    await page.goBack();
    await expect(page.getByTestId("library-track")).toHaveCount(1);
    expect(fs.readFileSync(first).equals(original)).toBe(true);
    fs.unlinkSync(first);
    await page.getByTestId("library-track").getByRole("button", { name: "Open album" }).click();
    await expect(panel).toContainText("Only indexed tags");
    await page.reload();
    await panel.getByRole("button", { name: "Close" }).press("Enter");
    await expect(detail.getByText("File missing", { exact: true })).toBeVisible();
    await checkMobileThemes(page, async () => {
      await expect(detail.getByText("File missing", { exact: true })).toBeVisible();
    });
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
