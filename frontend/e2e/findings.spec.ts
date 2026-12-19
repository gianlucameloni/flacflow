import { expect, test } from "./fixtures";

// DESIGN 18.9: a decision can be kept as is (it stops counting, nothing is written to the files) and restored,
// and a review opens as a panel next to the track grid
async function withDiscTotal(api: import("./fixtures").Api) {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const tracks = (await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`)).tracks;
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((t) => ({ track_id: t.id, ops: [{ op: "set", key: "DISCTOTAL", values: ["2"] }] })),
  });
  await api.applyPipeline(); // before it ran the pill says "Regole da applicare" and counts no decision
  return album!;
}

test("keep as is: a decision leaves the pill and the Export page count, and Restore brings it back", async ({ page, api }) => {
  const album = await withDiscTotal(api);

  await page.goto(`/#/album/${album.id}`);
  const head = page.getByTestId("strip-head");
  await expect(head).toHaveText(/Da rivedere \(1\)/);
  const item = page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" });
  await item.getByTestId("finding-keep").click();
  await expect(item).toHaveCount(0);
  await expect(page.getByTestId("review-ok")).toContainText("Tag obbligatori completi");

  // listed under Album info › Kept as is (n)
  await expect(page.getByTestId("album-details")).toHaveCount(0); // not a disclosure of the page: only the popover
  await page.getByTestId("details-toggle").click();
  const kept = page.getByTestId("status-kept-item").filter({ hasText: "DISCTOTAL dice 2 dischi" });
  await expect(kept).toHaveCount(1);
  await expect(page.getByTestId("album-details")).toContainText("Integrità");
  await expect(page.getByTestId("album-details")).toContainText("Lasciate così (1)");

  // the Export page counts nothing for it
  await page.goto("/#/export");
  await expect(page.getByTestId("selection-summary")).not.toContainText("da decidere");
  const row = page.getByTestId("export-album-row").first();
  await expect(row.getByTestId("status-pill")).not.toHaveText(/da decidere/);

  // Restore (from the album page) brings the decision back everywhere
  await page.goto(`/#/album/${album.id}`);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await page.getByTestId("status-kept-item").filter({ hasText: "DISCTOTAL dice 2 dischi" }).getByTestId("finding-restore").click();
  await expect(page.getByTestId("status-kept-item")).toHaveCount(0);
  await page.keyboard.press("Escape"); // closes the Album info popover
  await expect(page.getByTestId("album-details")).toHaveCount(0);
  await expect(page.getByTestId("strip-head")).toHaveText(/Da rivedere \(1\)/);
  await expect(page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" })).toHaveCount(1);
  await page.goto("/#/export");
  await expect(page.getByTestId("selection-summary")).toContainText("1 da decidere");
});

test("keep as is from the Export page popover, and a block cannot be kept", async ({ page, api }) => {
  await withDiscTotal(api);
  await page.goto("/#/export");
  const row = page.getByTestId("export-album-row").first();
  await row.getByTestId("album-status").click();
  const item = page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" });
  await item.getByTestId("finding-keep").click();
  await expect(item).toHaveCount(0);
  await expect(page.getByTestId("selection-summary")).not.toContainText("da decidere");
  // the API refuses a block
  const [album] = await api.albums();
  const r = await api.req.post(`/api/albums/${album!.id}/findings/nope/dismiss`);
  expect(r.status()).toBe(404);
});

test("review: the cover search opens as a panel on the album page (also from the side panel and by URL)", async ({ page, api }) => {
  await api.json("put", "/api/settings/general", { cover_min_side: 1000 });
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.route("**/api/albums/*/cover-search*", (route) =>
    route.request().method() !== "GET"
      ? route.fallback()
      : route.fulfill({ json: { candidates: [], errors: [], query: "Yuki Tanaka Night Signals", current: null, album_tracks: 6 } }),
  );

  // from a finding in the Export page popover: its action navigates to the album page with the panel open
  await page.goto("/#/export");
  await page.getByTestId("export-album-row").first().getByTestId("album-status").click();
  await page.locator("details summary").filter({ hasText: /^Note \(/ }).click();
  await page.getByTestId("status-item").filter({ hasText: /Copertina piccola/ }).getByTestId("finding-action").click();
  await expect(page).toHaveURL(new RegExp(`/album/${album!.id}\\?review=cover`));
  const panel = page.getByTestId("review-panel");
  await expect(panel).toBeVisible();
  await expect(panel).toHaveAttribute("data-kind", "cover");
  await expect(page.getByTestId("track-grid")).toBeVisible(); // the page stays behind the dialog
  await expect(panel.getByTestId("cover-search-input")).toBeVisible();

  await page.getByTestId("review-close").click();
  await expect(panel).toBeHidden();
  await expect(page).not.toHaveURL(/review=/);

  // from the cover area of the side panel (?focus selects the album's tracks)
  await page.goto(`/#/album/${album!.id}?focus=ALBUM`);
  await page.getByTestId("cover-search-open").click();
  await expect(panel).toBeVisible();
});

test("Album info: a definition table, a notes table with the action and Keep as is on one row, Escape closes", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("details-toggle").click();
  const details = page.getByTestId("album-details");
  await expect(details.locator("table th[scope=row]").first()).toHaveText("Integrità");
  await expect(details.locator("tr", { hasText: "Percorso" }).locator("td")).toHaveClass(/font-mono/);
  await expect(details.locator("li")).toHaveCount(0); // no bullets
  const row = details.getByTestId("status-item").first();
  await expect(row).toBeVisible();
  expect(await row.evaluate((e) => e.tagName)).toBe("TR");
  await expect(row.locator("td").last().getByTestId("finding-keep")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).toHaveCount(0);
});
