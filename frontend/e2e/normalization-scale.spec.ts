import type { AlbumContext, Matrix } from "../src/api/normalization";
import type { AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

test("300-track compilation keeps disc boundaries and keyboard navigation at 390px", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const source = await api.json<AlbumTracks>("get", url + "/tracks");
  const context = await api.json<AlbumContext>("get", url + "/normalization");
  const tracks = Array.from({ length: 300 }, (_, position) => {
    const disc = Math.floor(position / 25) + 1;
    const number = position % 25 + 1;
    const filename = `Disc ${disc} Track ${number}.flac`;
    const tags = {
      DISCNUMBER: [String(disc)], TRACKNUMBER: [String(number)],
      ALBUM: ["Summer Festival"], ALBUMARTIST: ["Various Artists"],
      TITLE: [`演奏 ${position + 1}`], ARTIST: [`Band ${disc}`],
    };
    return { ...source.tracks[0]!, id: 1000 + position, position, disc, filename, tags, original_tags: tags };
  });
  const matrix: Matrix = {
    tracks: tracks.map(({ id, tags }, index) => {
      // Only the two sides of the first disc boundary change.
      const after = index === 24 || index === 25 ? { ...tags, TITLE_INTL: [`Live ${index + 1}`] } : tags;
      return { id, before: tags, after, rules: after };
    }),
    destinations: [], before: [],
  };
  await page.route("**" + url + "/tracks", route => route.fulfill({ json: { ...source, tracks } }));
  await page.route("**" + url + "/normalization", route => route.fulfill({ json: {
    ...context, rule_preview: null, tags: Object.fromEntries(tracks.map(track => [track.id, track.tags])),
  } }));
  await page.route("**" + url + "/metadata-review/preview", route => route.fulfill({ json: matrix }));
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").press("Enter");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId("norm-next").press("Enter");
  await page.getByTestId("norm-local-continue").press("Enter");
  await page.getByTestId("norm-next").press("Enter");
  await page.getByTestId("norm-next").press("Enter");

  const review = page.getByTestId("norm-matrix");
  const table = review.locator("table[aria-rowcount]");
  await expect(table).toHaveAttribute("aria-rowcount", "301");
  await expect(table.getByRole("button", { name: "Track 1 · 1 details" })).toBeVisible();
  expect(await table.locator("tbody button").count()).toBeLessThan(60);
  expect(await review.evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(390);
  await table.evaluate(el => { const box = el.parentElement!; box.scrollTop = box.scrollHeight; });
  const last = table.getByRole("button", { name: "Track 12 · 25 details" });
  await last.press("Enter");
  const detail = page.getByTestId("norm-detail");
  await expect(detail).toContainText("演奏 300");
  await expect(detail.getByRole("button", { name: /Next/ })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(last).toBeFocused();

  await review.getByRole("checkbox", { name: "Changed tracks only" }).press("Space");
  await expect(table).toHaveAttribute("aria-rowcount", "3");
  await table.getByRole("button", { name: "Track 1 · 25 details" }).press("Enter");
  await expect(detail).toContainText("Live 25");
  await detail.getByRole("button", { name: /Next/ }).press("Enter");
  await expect(detail).toContainText("Disc 2 Track 1.flac");
  await expect(detail).toContainText("Live 26");
  await page.keyboard.press("Escape");
  await expect(review).toBeVisible();
});
