import { expect, test } from "./fixtures";

// 1x1 PNG served for the candidate thumbnails
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

const CANDIDATES = [
  { id: "caa:release:1", provider: "caa", scope: "release", title: "Night Signals", artist: "Yuki Tanaka", year: "2026", tracks: 6, thumb_url: "https://covers.invalid/release/thumb.png", full_url: "https://covers.invalid/release/full.jpg", width: 1400, height: 1400, exact: false, tracks_mismatch: false, unrelated: false },
  { id: "caa:release:2", provider: "caa", scope: "release", title: "Night Signals (Deluxe)", artist: "Yuki Tanaka", year: "2026", tracks: 12, thumb_url: "https://covers.invalid/caa/thumb.png", full_url: "https://covers.invalid/caa/full.jpg", width: 1200, height: 1200, exact: true, tracks_mismatch: true, unrelated: false },
  { id: "caa:release-group:3", provider: "caa", scope: "release-group", title: "Night Signals", artist: "Yuki Tanaka", year: "2020", tracks: null, thumb_url: "https://covers.invalid/release-group/thumb.png", full_url: "https://covers.invalid/release-group/full.jpg", width: null, height: null, exact: false, tracks_mismatch: false, unrelated: false },
];

test("cover search (mocked API): a small cover offers 'Find a better cover', the candidate is applied", async ({ page, api }) => {
  // 600 px covers count as small with a 1000 px minimum
  await api.json("put", "/api/settings/general", { cover_min_side: 1000 });
  {
    await api.openWorkspace("Acquisti/2026-12 OTOTOY");
    const [album] = await api.albums();

    let searchQuery: string | null = null;
    let applyBody: unknown = null;
    await page.route("**/covers.invalid/**", (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
    await page.route("**/api/albums/*/cover-search*", (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      searchQuery = new URL(route.request().url()).searchParams.get("q");
      return route.fulfill({ json: { candidates: CANDIDATES, errors: [], query: "Yuki Tanaka Night Signals", current: null, album_tracks: 6 } });
    });
    // the probe fails: the cards keep the provider's own size label
    await page.route("**/api/cover-search/probe", (route) =>
      route.fulfill({ json: { results: CANDIDATES.map((c) => ({ full_url: c.full_url, error: { code: "cover_search.probe_failed", params: {} } })) } }),
    );
    await page.route("**/api/albums/*/cover-search/apply", (route) => {
      applyBody = route.request().postDataJSON();
      return route.fulfill({ json: { changeset: null, workspace: {}, picture: { hash: "0".repeat(64), mime: "image/jpeg", width: 1400, height: 1400, size: 1000 } } });
    });

    await page.goto(`/#/album/${album!.id}`);
    // a note with a review action is a suggestion: its own row on the album page, not under Details
    const warning = page.getByTestId("suggestion-item").filter({ hasText: /Copertina piccola/ });
    await expect(warning).toBeVisible();
    await warning.getByTestId("suggestion-review").click();

    // a drawer on the album page, not a modal: the track grid stays visible next to it
    const panel = page.getByTestId("review-panel");
    await expect(panel).toBeVisible();
    await expect(panel).toHaveAttribute("data-kind", "cover");
    await expect(page.getByTestId("track-grid")).toBeVisible();
    const dialog = page.getByTestId("cover-search-dialog");
    const cards = dialog.getByTestId("cover-candidate");
    await expect(cards).toHaveCount(3);
    expect(searchQuery).not.toBeNull();
    await expect(cards.nth(0)).toContainText("Cover Art Archive");
    await expect(cards.nth(0)).toContainText("Edizione");
    await expect(cards.nth(0)).toContainText("fino a 1400×1400");
    await expect(cards.nth(1)).toContainText("Cover Art Archive");
    await expect(cards.nth(1)).toContainText("1200×1200");
    await expect(cards.nth(1)).toContainText("12 tracce (l'album ne ha 6)");
    await expect(cards.nth(2)).toContainText("Gruppo di pubblicazioni");

    const use = dialog.getByRole("button", { name: "Usa questa copertina" });
    await expect(use).toBeDisabled();
    await cards.nth(0).click();
    await expect(cards.nth(0)).toHaveAttribute("aria-pressed", "true");
    await use.click();

    expect(applyBody).toEqual({ full_url: "https://covers.invalid/release/full.jpg", provider: "caa" });
    await expect(page.getByText("Copertina da Cover Art Archive applicata")).toBeVisible();
    await expect(panel).toBeHidden();
  }
});

test("cover search probe shows measured sizes, preserves distinct artwork and flags other results", async ({ page, api }) => {
  await api.json("put", "/api/settings/general", { cover_min_side: 1000 });
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();

  const cand = (id: string, title: string, artist: string, extra: Record<string, unknown> = {}) => ({
    id, provider: "caa", scope: "release", title, artist, year: "2008", tracks: 6,
    thumb_url: `https://covers.invalid/${id}/thumb.png`, full_url: `https://covers.invalid/${id}/full.jpg`,
    width: null, height: null, exact: false, tracks_mismatch: false, unrelated: false, ...extra,
  });
  const list = [
    cand("caa:1", "I Am The Movie", "Motion City Soundtrack"),
    cand("caa:2", "I Am The Movie", "Motion City Soundtrack"),
    cand("caa:3", "I Am The Movie", "Motion City Soundtrack"),
    cand("caa:4", "I Am The Movie", "Motion City Soundtrack", { scope: "release-group" }),
    cand("caa:9", "WHEN WE ALL FALL ASLEEP", "Billie Eilish", { unrelated: true }),
  ];
  const real: Record<string, unknown> = {
    "caa:1": { width: 1425, height: 1425, bytes: 1_200_000, format: "jpeg" },
    "caa:2": { width: 1000, height: 1000, bytes: 300_000, format: "jpeg" },
    "caa:3": { width: 1200, height: 1000, bytes: 400_000, format: "jpeg" },
    "caa:4": { width: 1200, height: 1000, bytes: 400_000, format: "jpeg" },
    "caa:9": { width: 3000, height: 3000, bytes: 5_000_000, format: "jpeg" },
  };
  let probeBody: { items: { provider: string; full_url: string }[] } | null = null;
  let probeCalls = 0;
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  await page.route("**/covers.invalid/**", (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
  await page.route("**/api/albums/*/cover-search*", (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    return route.fulfill({ json: { candidates: list, errors: [], query: "Motion City Soundtrack I Am The Movie", current: { hash: "0".repeat(64), mime: "image/jpeg", width: 600, height: 600, size: 90_000 }, album_tracks: 6 } });
  });
  await page.route("**/api/cover-search/probe", async (route) => {
    probeCalls += 1;
    probeBody = route.request().postDataJSON();
    await gate;
    return route.fulfill({ json: { results: probeBody!.items.map((i) => ({ full_url: i.full_url, ...(real[i.full_url.split("/")[3]!] as object) })) } });
  });

  await page.goto(`/#/album/${album!.id}`);
  const warning = page.getByTestId("suggestion-item").filter({ hasText: /Copertina piccola/ });
  await warning.getByTestId("suggestion-review").click();
  const dialog = page.getByTestId("cover-search-dialog");
  const main = dialog.locator('[data-testid="cover-candidate"][data-section="main"]');
  const others = dialog.locator('[data-testid="cover-candidate"][data-section="others"]');

  // while the probe is pending every card says "measuring…" (before: the provider's own label where it has one)
  await expect(main).toHaveCount(4);
  await expect(main.getByTestId("cover-size").filter({ hasText: "misurazione…" })).toHaveCount(4);
  await expect(dialog.getByTestId("cover-largest")).toHaveCount(0);
  release();

  // one request, all candidates
  await expect(main.nth(0).getByTestId("cover-size")).toContainText("1425×1425 · 1,2 MB");
  expect(probeCalls).toBe(1);
  expect(probeBody!.items).toHaveLength(5);
  expect(probeBody!.items[0]).toEqual({ provider: "caa", full_url: "https://covers.invalid/caa:1/full.jpg" });

  // Distinct images can have identical dimensions and file size.
  await expect(main).toHaveCount(4);
  await expect(main.nth(1).getByTestId("cover-size")).toContainText("1000×1000 · 300 kB");
  await expect(main.nth(2)).toContainText("Edizione");
  await expect(main.nth(3)).toContainText("Gruppo di pubblicazioni");
  await expect(main.nth(2).getByTestId("cover-size")).toContainText("1200×1000 · 400 kB");
  await expect(main.nth(3).getByTestId("cover-size")).toContainText("1200×1000 · 400 kB");

  // not square, only on the non-square one
  await expect(main.nth(2)).toContainText("non quadrata");
  await expect(main.nth(0)).not.toContainText("non quadrata");

  // "largest" on the biggest real image among the main results (the unrelated 3000x3000 does not count)
  await expect(dialog.getByTestId("cover-largest")).toHaveCount(1);
  await expect(main.nth(0).getByTestId("cover-largest")).toBeVisible();

  // the year is on its own line, never truncated with the artist
  await expect(main.nth(2)).toContainText("2008");

  // unrelated results: collapsed section, same kind of card
  const section = dialog.getByTestId("cover-others");
  await expect(section).toContainText("Altri risultati (1)");
  await expect(others).toHaveCount(1);
  await expect(others.first()).toBeHidden();
  await section.locator("summary").click();
  await expect(others.first()).toBeVisible();
  await expect(others.first().getByTestId("cover-size")).toContainText("3000×3000 · 5,0 MB");

  // the current cover is shown the same way, with the mark when not square
  await expect(dialog.getByTestId("cover-search-current")).toContainText("600×600 · 90 kB");
});

test("cover comparison shows both sources and zooms them together before applying", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const candidate = CANDIDATES[2]!;
  const hash = "0".repeat(64);
  await page.route("**/covers.invalid/**", (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
  await page.route(`**/api/pictures/${hash}?size=0`, (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
  await page.route("**/api/albums/*/cover-search?*", (route) => route.fulfill({ json: {
    candidates: [candidate], errors: [], query: "Night Signals", album_tracks: 6,
    current: { hash, mime: "image/png", width: 600, height: 600, size: 90000 },
  } }));
  await page.route("**/api/cover-search/probe", (route) => route.fulfill({ json: {
    results: [{ full_url: candidate.full_url, width: 1200, height: 1000, bytes: 280000, format: "jpeg" }],
  } }));
  let applied = false;
  await page.route("**/cover-search/apply", (route) => {
    applied = true;
    return route.fulfill({ json: { changeset: null, workspace: {} } });
  });

  await page.goto(`/#/album/${album!.id}?review=cover`);
  await page.getByTestId("cover-candidate").click();
  await page.getByTestId("cover-compare-open").click();
  const comparison = page.getByTestId("cover-comparison");
  await expect(comparison).toBeVisible();
  await expect(comparison).toContainText("Copertina incorporata");
  await expect(comparison).toContainText("600×600");
  await expect(comparison).toContainText("Cover Art Archive · Gruppo di pubblicazioni");
  await expect(comparison).toContainText("1200×1000");

  const images = comparison.getByTestId("cover-comparison-image");
  await expect(images).toHaveCount(2);
  const zoom = comparison.getByRole("slider", { name: "Zoom sincronizzato" });
  await zoom.focus();
  await zoom.press("End");
  await expect(images.nth(0)).toHaveCSS("transform", "matrix(4, 0, 0, 4, 0, 0)");
  await expect(images.nth(1)).toHaveCSS("transform", "matrix(4, 0, 0, 4, 0, 0)");
  await comparison.getByRole("button", { name: "Azzera zoom" }).click();
  await expect(zoom).toHaveValue("100");
  await comparison.getByTestId("cover-compare-back").click();
  await expect(comparison).toHaveCount(0);
  await expect(page.getByTestId("cover-search-apply")).toBeEnabled();
  expect(applied).toBe(false);
});

test("cover search shows fanart.tv provenance and applies the selected release-group cover", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const fanart = {
    ...CANDIDATES[2]!,
    id: "fanart:release-group:3",
    provider: "fanart",
    thumb_url: "https://covers.invalid/fanart/thumb.png",
    full_url: "https://covers.invalid/fanart/full.jpg",
  };
  const candidates = [CANDIDATES[0]!, fanart];
  const searchUrl = `**/api/albums/${album!.id}/cover-search`;
  const applyUrl = `${searchUrl}/apply`;

  await page.route("**/covers.invalid/**", (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
  await page.route(`${searchUrl}?*`, (route) => route.fulfill({
    json: { candidates, errors: [], query: "Night Signals", current: null, album_tracks: 6 },
  }));
  await page.route("**/api/cover-search/probe", (route) => route.fulfill({
    json: { results: candidates.map((c) => ({ full_url: c.full_url, width: 1000, height: 1000, bytes: 80000, format: "jpeg" })) },
  }));
  await page.route(applyUrl, (route) => route.fulfill({
    json: { changeset: null, workspace: {}, picture: { hash: "0".repeat(64), mime: "image/jpeg", width: 1000, height: 1000, size: 80000 } },
  }));

  await page.goto(`/#/album/${album!.id}?review=cover`);
  const cards = page.getByTestId("cover-search-dialog").getByTestId("cover-candidate");
  await expect(cards).toHaveCount(2);
  await expect(cards.first()).toContainText("Cover Art Archive");
  const fanartCard = cards.filter({ hasText: "fanart.tv" });
  await expect(fanartCard).toContainText("Gruppo di pubblicazioni");
  await fanartCard.click();

  const [request] = await Promise.all([
    page.waitForRequest(applyUrl),
    page.getByTestId("cover-search-apply").click(),
  ]);
  expect(request.postDataJSON()).toEqual({ full_url: fanart.full_url, provider: "fanart" });
  await expect(page.getByText("Copertina da fanart.tv applicata")).toBeVisible();
});

test("partial cover can be extended to the full album", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", "/api/tracks");
  await api.json("post", "/api/tracks/pictures", { action: "remove_all", track_ids: tracks.slice(1).map((track) => track.id) });
  await page.goto(`/#/album/${album!.id}`);
  const button = page.getByTestId("cover-extend");
  await expect(button).toBeVisible();
  await button.click();
  await expect(button).toHaveCount(0);
  await expect.poll(async () => {
    const current = await api.json<{ tracks: { pictures: unknown[] }[] }>("get", "/api/tracks");
    return current.tracks.filter((track) => track.pictures.length > 0).length;
  }).toBe(tracks.length);
});
