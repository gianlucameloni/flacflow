import type { AllTracks, ExportProfile } from "../src/api/types";
import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test.use({ locale: "en-US", hasTouch: true });

test("album and all-tracks headers explain the filtered tracks without sorting or changing tags", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const read = () => api.json<AllTracks>("get", "/api/tracks");
  const { tracks } = await read();
  const first = tracks.find(tr => !tr.lossy)!;
  const second = tracks.find(tr => tr.lossy && tr.codec === "mp3")!;
  await api.json("post", "/api/tracks/edit", { items: [first, second].map(tr => ({
    track_id: tr.id,
    ops: ["ARTISTS", "ALBUMARTISTS"].map(key => ({ op: "set", key, values: ["Duo, Inc.", "AC/DC"] })),
  })) });
  const before = await read();
  const [profile] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  const url = `/api/export-profiles/${profile!.id}`;
  try {
    await api.json("put", url, {
      ...profile,
      flac: { ...profile!.flac, enabled: true, artist_mode: "primary_list" },
      mp3: { ...profile!.mp3, enabled: true, artist_mode: "credit_only" },
    });
    let requests = 0;
    page.on("request", r => { if (r.url().endsWith("/tracks/export-hints")) requests++; });
    await page.goto(`/#/album/${first.album_id}`);
    const grid = page.getByTestId("track-grid");
    const header = grid.locator('[data-col-head="tag:ARTISTS"]');
    const info = header.locator("[data-export-hint]");
    const tip = grid.getByRole("tooltip");
    await info.hover();
    const label = header.locator("button").first();
    expect(await label.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await expect(tip).toContainText("Used in ARTIST");
    await expect(tip).toContainText("Not exported");
    await info.focus();
    await info.press("Escape");
    await expect(tip).toHaveCount(0);
    await expect(header).not.toHaveAttribute("aria-sort");
    await expect(grid.locator('[data-export-hint="GENRE"]')).toHaveCount(0);
    await page.goto("/#/");
    await page.getByRole("tab", { name: "All tracks" }).click();
    await info.click();
    await expect(tip).toContainText("FLAC");
    const count = requests;
    await page.getByTestId("album-filter").selectOption(String(second.album_id));
    await expect(info).toBeVisible();
    await info.click();
    await expect(tip).toContainText("MP3");
    await expect(tip).not.toContainText("FLAC");
    await info.press("Escape");
    expect(requests).toBe(count);
    await checkMobileThemes(page, async () => {
      const albumInfo = grid.locator('[data-export-hint="ALBUMARTISTS"]');
      await albumInfo.tap();
      await expect(tip).toBeInViewport({ ratio: 1 });
      await albumInfo.press("Escape");
    });
    expect((await read()).tracks.map(t => t.tags)).toEqual(before.tracks.map(t => t.tags));

    // Editing one title only reprojects that track, even after filtering the grid.
    const title = grid.locator('[data-cell$=":tag:TITLE"]').first();
    await title.dblclick();
    const editor = title.getByTestId("cell-editor");
    await editor.fill("Changed title");
    const updated = page.waitForRequest(r => r.url().endsWith("/tracks/export-hints"));
    await editor.press("Enter");
    expect((await updated).postDataJSON().track_ids).toHaveLength(1);
    await expect(info).toBeVisible();
  } finally {
    await api.json("put", url, profile);
  }
});
