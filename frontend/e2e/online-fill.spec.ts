import { type Page, type Route } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

// DESIGN 18.19: guided fill of missing tags. The lookup (MusicBrainz, Discogs) is mocked at the API level with
// an answer shaped like the backend's; applying goes to the real backend, so the tags written are checked for real.

interface Trk {
  id: number;
  tags: Record<string, string[]>;
}

const msg = (where: string) => ({ code: "intl.detail_bare", params: { where }, message: where });

const release = (source: string, id: string, confidence: string, tracks: number) => ({
  source, id: `${source}:${id}`, title: "Night Signals", artist: "Aria Nova", date: "2026-12-01", tracks, confidence, detail: msg(source),
  country: null, formats: [], label: null, catno: null, barcode: null, discogs_id: null,
  provides: null, date_checked: true, date_matches: true,
});

async function album(api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [a] = await api.albums();
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a!.id}/tracks`);
  return { album: a!, tracks, ids: tracks.map((t) => t.id) };
}

/** What `GET /api/albums/{id}/online-fill` answers: the fields come in this order (GENRE last on purpose). */
function canned(ids: number[], opts: { confirmed?: boolean; none?: boolean } = {}) {
  const confirmed = opts.confirmed ?? true;
  const field = (tag: string, value: string, source: string, level: string, ticked: boolean) => ({
    tag, value, source, release: `${source}:11`, level, ticked, track_ids: ids, scope: "album", current: [],
  });
  const candidates = opts.none ? [] : [release("musicbrainz", "11", confirmed ? "full" : "low", ids.length), release("musicbrainz", "22", "low", ids.length)];
  return {
    release_candidates: candidates,
    chosen: opts.none ? null : "musicbrainz:11",
    confirmed: !opts.none && confirmed,
    by_barcode: false,
    barcode: null,
    fields: opts.none
      ? []
      : confirmed
        ? [field("LABEL", "Moon Records", "musicbrainz", "edition", true), field("ORIGINALDATE", "2026-11-24", "musicbrainz", "group", true), field("GENRE", "Pop", "musicbrainz", "hint", false)]
        : [], // a low-confidence match that is not the user's pick: no field at all
    differs: [] as unknown[],
    errors: [{ source: "musicbrainz", error: "MusicBrainz non risponde" }],
    sources: { discogs: "not_configured" },
    asked: ["MusicBrainz"],
  };
}

async function mockLookup(page: Page, body: (q: URLSearchParams) => unknown, seen: { gets: URLSearchParams[]; posts: unknown[] }) {
  const handler = async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.pathname.endsWith("/online-fill")) {
      seen.gets.push(url.searchParams);
      return route.fulfill({ json: body(url.searchParams) });
    }
    if (req.method() === "POST") seen.posts.push(req.postDataJSON());
    return route.fallback();
  };
  await page.route("**/api/albums/*/online-fill*", handler);
  await page.route("**/api/albums/*/online-fill/**", handler);
}

test("«Suggest from online» on a missing tag: the field comes first, only the requested tag can be preselected, one Apply writes them", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, () => canned(ids), seen);

  await page.goto(`/#/album/${a.id}`);
  await page.getByTestId("details-toggle").click(); // the recommended-tag notes are listed in Album info
  await expect(page.getByText("Completezza delle tracce", { exact: true })).toBeVisible();
  const item = page.locator('[data-testid="status-item"][data-key="tag_recommended:GENRE"]');
  await expect(item).toHaveCount(1);
  await expect(item.getByTestId("finding-action")).toHaveAttribute("data-action-type", "focus"); // the first action is unchanged
  const secondary = item.getByTestId("finding-action-secondary");
  await expect(secondary).toHaveText("Suggerisci da online");
  expect(seen.gets).toHaveLength(0); // nothing is asked until the user asks
  await secondary.click();

  await expect(page).toHaveURL(/review=online_fill/);
  await expect(page).toHaveURL(/field=GENRE/);
  const panel = page.getByTestId("review-panel");
  await expect(panel).toHaveAttribute("data-kind", "online_fill");
  await expect(panel.getByTestId("intl-release")).toContainText("Night Signals");
  await expect(panel.getByTestId("of-errors")).toContainText("MusicBrainz: MusicBrainz non risponde");
  await expect(panel.getByTestId("of-confirm")).toHaveCount(0); // a confirmed release asks nothing

  const rows = panel.getByTestId("of-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toHaveAttribute("data-tag", "GENRE"); // the field of the finding first
  await expect(rows.first()).toHaveAttribute("data-first", "1");
  await expect(rows.first()).toHaveClass(/shadow-\[inset_3px/); // the highlighted row: inset accent, no outline on the text
  const genre = rows.filter({ hasText: "GENRE" });
  const label = rows.filter({ hasText: "LABEL" });
  await expect(genre.getByTestId("of-check")).not.toBeChecked(); // a genre is a hint: never pre-ticked
  await expect(genre.getByTestId("of-source")).toContainText("MusicBrainz");
  await expect(label.getByTestId("of-check")).not.toBeChecked();
  await expect(label.getByTestId("of-value")).toHaveText("Moon Records");
  await expect(label.getByTestId("of-source")).toHaveText("MusicBrainz");
  await expect(label.getByTestId("of-current")).toContainText("(vuoto)");

  const apply = panel.getByTestId("of-apply");
  await expect(apply).toHaveText("Applica selezionati (0)");
  await genre.getByTestId("of-check").check();
  await expect(apply).toHaveText("Applica selezionati (1)");
  await label.getByTestId("of-check").check();
  await panel.getByTestId("of-row").filter({ hasText: "ORIGINALDATE" }).getByTestId("of-check").uncheck();
  await apply.click();

  await expect.poll(() => seen.posts.length).toBe(1);
  expect(seen.posts[0]).toEqual({
    edits: [
      { tag: "GENRE", value: "Pop", track_ids: ids, source: "musicbrainz" },
      { tag: "LABEL", value: "Moon Records", track_ids: ids, source: "musicbrainz" },
    ],
  });
  await expect(page.getByText(`Tag compilati (${ids.length * 2} tag)`)).toBeVisible();
  await expect(panel).toBeHidden();
  await expect(page).not.toHaveURL(/review=/);

  // the real backend wrote them, one value per track, and nothing else
  const after = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a.id}/tracks`);
  for (const t of after.tracks) {
    expect(t.tags["GENRE"]).toEqual(["Pop"]);
    expect(t.tags["LABEL"]).toEqual(["Moon Records"]);
    expect(t.tags["ORIGINALDATE"]).toBeUndefined();
  }
});

test("a release that is not certain asks «Is this your album?»; «Use it» previews that release without a write", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, (q) => canned(ids, { confirmed: !!q.get("release") }), seen);

  await page.goto(`/#/album/${a.id}?review=online_fill`);
  const panel = page.getByTestId("review-panel");
  await expect(panel.getByTestId("of-confirm")).toContainText("È il tuo album?");
  await expect(panel.getByTestId("of-release-select").locator("option")).toHaveCount(2);
  await expect(panel.getByTestId("of-confirm-hint")).toBeVisible();
  // the match may be another album: no field rows at all until the user confirms
  await expect(panel.getByTestId("of-row")).toHaveCount(0);
  await expect(panel.getByTestId("of-apply")).toBeDisabled();

  await panel.getByTestId("of-use-release").click();
  await expect.poll(() => seen.gets.some((g) => g.get("release") === "musicbrainz:11")).toBe(true);
  await expect(panel.getByTestId("of-confirm")).toHaveCount(0);
  await expect(panel.getByTestId("of-row")).toHaveCount(3); // the edition fields appear
  await expect(panel.getByTestId("of-apply")).toHaveText("Applica selezionati (0)");
  expect(seen.posts).toHaveLength(0);

  // picking another release in the select asks for it
  await panel.getByTestId("of-release-select").selectOption("musicbrainz:22");
  await expect.poll(() => seen.gets.some((g) => g.get("release") === "musicbrainz:22")).toBe(true);
  await panel.getByTestId("review-close").click();
  await expect(panel).toBeHidden();
});

test("nothing matched: one line naming the sources asked and a search box that asks with the artist typed", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, () => canned(ids, { none: true }), seen);
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  const panel = page.getByTestId("review-panel");
  await expect(panel.getByTestId("of-no-match")).toContainText("MusicBrainz");
  await expect(panel.getByTestId("of-row")).toHaveCount(0);
  await expect(panel.getByTestId("of-apply")).toBeDisabled();
  await panel.getByTestId("of-query").fill("Aria N.");
  await panel.getByTestId("of-search").click();
  await expect.poll(() => seen.gets.some((g) => g.get("q") === "Aria N.")).toBe(true);
});

test("«Check against online databases»: a row that looks different is never ticked; Replace writes it in one undoable step", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const diff = (tag: string, value: string, current: string[], severity: string, reason: string) => ({
    tag, value, source: "musicbrainz", release: "musicbrainz:22", level: "edition", ticked: false, track_ids: ids, scope: "album", current, severity, reason,
  });
  await mockLookup(page, () => ({
    ...canned(ids),
    fields: [],
    differs: [diff("DATE", "2031", ["2015"], "warn", "year_differs"), diff("LABEL", "Moon Records", ["Other Label"], "info", "value_differs")],
  }), seen);

  await page.goto(`/#/album/${a.id}`);
  expect(seen.gets).toHaveLength(0); // no permanent finding, nothing asked until the user asks
  await page.getByTestId("more-button").click();
  await page.getByTestId("online-validate-menu").click();
  await expect(page).toHaveURL(/review=online_fill/);
  await expect(page).toHaveURL(/mode=validate/);
  expect(seen.gets.at(-1)?.get("mode")).toBe("validate");

  const panel = page.getByTestId("review-panel");
  await expect(panel.getByTestId("of-differs")).toContainText("Sembra diverso dai dati online");
  const rows = panel.getByTestId("of-diff-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.first().getByTestId("of-diff-check")).not.toBeChecked();
  await expect(rows.first().getByTestId("of-diff-reason")).toContainText("L'anno è diverso.");
  await expect(rows.nth(1)).toHaveAttribute("data-severity", "info");
  await expect(panel.getByTestId("of-apply")).toBeDisabled(); // nothing ticked by default

  await rows.first().getByTestId("of-diff-check").check();
  await expect(panel.getByTestId("of-apply")).toHaveText("Applica selezionati (1)");
  await panel.getByTestId("of-apply").click();
  await expect.poll(() => seen.posts.length).toBe(1);
  expect(seen.posts[0]).toEqual({ edits: [{ tag: "DATE", value: "2031", track_ids: ids, source: "musicbrainz", replace: true }] });

  await expect(page).not.toHaveURL(/review=/); // closed once the apply answered
  const after = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a.id}/tracks`);
  for (const t of after.tracks) expect(t.tags["DATE"]).toEqual(["2031"]);
});

test("comparison opens on the used edition and cancel preserves the tag review", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const longName = "Edition title with a long subtitle " + "Unbroken".repeat(12);
  const longTrackTitle = "Edition opener " + "Unbroken".repeat(12);
  await mockLookup(page, () => {
    const data = canned(ids);
    return { ...data, release_candidates: [data.release_candidates[0], { ...data.release_candidates[1], title: longName }] };
  }, seen);
  const evidenceRequests: string[] = [];
  await page.route("**/edition-evidence?*", (route) => {
    const release = new URL(route.request().url()).searchParams.get("release")!;
    evidenceRequests.push(release);
    return route.fulfill({ json: {
      release, facts: { BARCODE: "4006381333931", LABEL: "Edition Records", PUBLISHER: "New Publisher" },
      tracks: [{ disc: 2, number: 1, title: longTrackTitle, duration: 141 }], error: null,
    } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  const opener = page.getByTestId("compare-editions");
  const label = page.getByTestId("of-row").filter({ hasText: "LABEL" }).getByTestId("of-check");
  await expect(label).toBeChecked();
  await label.uncheck();
  await opener.click();
  const comparison = page.getByTestId("edition-match");
  const previewRelease = comparison.getByTestId("edition-preview-release");
  const selector = comparison.getByRole("combobox", { name: "Edizione online da esaminare" });
  await expect(page.getByTestId("review-panel").getByRole("combobox")).toHaveCount(1);
  await expect(selector).toHaveValue("musicbrainz:11");
  await expect(previewRelease).toContainText("Edizione usata per i tag");
  await expect.poll(() => evidenceRequests).toEqual(["musicbrainz:11"]);
  await selector.selectOption("musicbrainz:22");
  await expect(previewRelease).toContainText(longName);
  await expect(previewRelease).not.toContainText("Edizione usata per i tag");
  await expect(comparison).toContainText("4006381333931");
  await expect(comparison).toContainText("New Publisher");
  const tracklist = comparison.getByTestId("edition-tracklist");
  const onlineTrack = tracklist.getByRole("row").filter({ hasText: longTrackTitle }).getByRole("cell").nth(1);
  await expect(onlineTrack).toContainText(longTrackTitle);
  await expect(onlineTrack).toContainText("Disco 2 · Traccia 1");
  await expect(onlineTrack).toContainText("2:21");
  for (const table of [comparison.getByTestId("edition-facts"), tracklist]) {
    await expect.poll(() => table.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await expect(page.getByTestId("of-apply")).toBeHidden();
  await comparison.getByTestId("edition-cancel").click();
  await expect(comparison).toHaveCount(0);
  await expect(opener).toBeFocused();
  await expect(label).not.toBeChecked();
  await expect(page.getByTestId("of-release-select")).toHaveValue("musicbrainz:11");
  expect(seen.gets).toHaveLength(1);
  expect(seen.posts).toHaveLength(0);
});

test("the single matched edition can be previewed and explicitly chosen for tag review", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, () => {
    const data = canned(ids);
    return { ...data, release_candidates: data.release_candidates.slice(0, 1) };
  }, seen);
  await page.route("**/edition-evidence?*", (route) => route.fulfill({ json: {
    release: "musicbrainz:11", facts: {}, tracks: [], error: null,
  } }));
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  await expect(page.getByTestId("compare-online-editions")).toHaveCount(0);
  await page.getByTestId("compare-editions").click();
  const comparison = page.getByTestId("edition-match");
  await expect(comparison.getByTestId("edition-preview-release")).toContainText("Night Signals");
  await expect(comparison.getByTestId("edition-candidate")).toHaveCount(0);
  await comparison.getByTestId("edition-confirm").click();
  await expect(comparison).toHaveCount(0);
  await expect.poll(() => seen.gets.some((params) => params.get("release") === "musicbrainz:11" && params.get("mode") === "edition")).toBe(true);
  await expect(page.getByTestId("of-apply")).toBeDisabled();
  expect(seen.posts).toHaveLength(0);
});

const onlinePairReleases = [
  { ...release("musicbrainz", "11", "full", 2), title: "Night Signals (original CD)", date: "2016-12-01", country: "JP", formats: [{ name: "cd", qty: 1 }] },
  { ...release("discogs", "22", "low", 1), title: "Night Signals (deluxe LP)", date: "2020-05-04", country: "Italy", formats: [{ name: "vinyl", qty: 2 }], label: "Moon Records", catno: "MOON 023", barcode: "4006381333931" },
  { ...release("musicbrainz", "33", "low", 2), title: "Night Signals (digital remaster)", date: "2026-03-26", formats: [{ name: "digital", qty: 1 }] },
];

test("online comparison previews a distinct pair across sources and only uses the chosen edition", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, (params) => ({
    ...canned(ids),
    chosen: params.get("release") || "musicbrainz:11",
    release_candidates: [...onlinePairReleases, onlinePairReleases[1]],
  }), seen);
  await page.route("**/edition-evidence?*", (route) => {
    const ref = new URL(route.request().url()).searchParams.get("release");
    const discogs = ref === "discogs:22";
    return route.fulfill({ json: {
      release: ref,
      facts: { LABEL: discogs ? "Moon Records" : "First Press", ...(discogs && { PUBLISHER: "New Publisher" }) },
      tracks: discogs
        ? [{ disc: 2, number: 1, title: "Opening (extended mix)", duration: 141 }]
        : [{ disc: 1, number: 1, title: "Opening", duration: 133 }, { disc: 1, number: 2, title: "Harbor Lights", duration: 200 }],
      error: null,
    } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  const compare = page.getByTestId("compare-online-editions");
  await compare.click();
  const comparison = page.getByTestId("edition-match");
  const first = comparison.getByRole("combobox", { name: "Prima edizione online" });
  const second = comparison.getByRole("combobox", { name: "Seconda edizione online" });
  await expect(first).toHaveValue("musicbrainz:11");
  await expect(second).toHaveValue("discogs:22");
  await expect(first.locator("option")).toHaveCount(3);
  await expect(first.locator('option[value="discogs:22"]')).toBeDisabled();
  await expect(second.locator('option[value="musicbrainz:11"]')).toBeDisabled();
  await expect(comparison.getByTestId("edition-left-release")).toContainText("MusicBrainz");
  await expect(comparison.getByTestId("edition-preview-release")).toContainText("Discogs");

  const facts = comparison.getByTestId("edition-facts");
  const tracklist = comparison.getByTestId("edition-tracklist");
  for (const [label, expected] of [
    ["Data di questa edizione", ["2016-12-01", "2020-05-04", "Diverso"]],
    ["Paese", ["JP", "Italy", "Diverso"]],
    ["Formato", ["CD", "2×Vinile"]],
    ["Numero di catalogo", ["—", "MOON 023"]],
    ["Codice a barre", ["4006381333931"]],
    ["Etichetta", ["First Press", "Moon Records", "Diverso"]],
    ["Editore", ["—", "New Publisher"]],
  ] as const) {
    const row = facts.getByRole("row", { name: new RegExp(`^${label}`) });
    for (const value of expected) await expect(row).toContainText(value);
  }
  await expect(tracklist.getByRole("row").nth(1)).toContainText("Disco 1 · Traccia 1");
  await expect(tracklist.getByRole("row").nth(3)).toContainText("Disco 2 · Traccia 1");
  await expect(tracklist.getByRole("row").nth(1)).toContainText("2:13");
  await expect(tracklist.getByRole("row").nth(3)).toContainText("2:21");
  await expect(tracklist.getByRole("row").nth(2)).toContainText("Nessuna traccia in questa riga");
  for (const table of [facts, tracklist]) {
    await expect.poll(() => table.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  }

  await first.selectOption("musicbrainz:33");
  await expect(comparison.getByTestId("edition-left-release")).toContainText("digital remaster");
  await second.selectOption("musicbrainz:11");
  await expect(comparison.getByTestId("edition-preview-release")).toContainText("original CD");
  await expect(first.locator('option[value="musicbrainz:11"]')).toBeDisabled();
  await comparison.getByTestId("edition-cancel").click();
  await expect(compare).toBeFocused();
  await expect(page.getByTestId("of-release-select")).toHaveValue("musicbrainz:11");
  expect(seen.gets).toHaveLength(1);
  expect(seen.posts).toHaveLength(0);

  await compare.click();
  await comparison.getByTestId("edition-confirm-second").click();
  await expect.poll(() => seen.gets.some((params) => params.get("release") === "discogs:22" && params.get("mode") === "edition")).toBe(true);
  await expect(page.getByTestId("intl-release")).toContainText("deluxe LP");
  await expect(page.getByTestId("of-apply")).toBeDisabled();
  expect(seen.posts).toHaveLength(0);
});

test("comparison uses the iTunes candidate’s storefront for its tracklist", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const requests: URLSearchParams[] = [];
  await mockLookup(page, () => ({
    ...canned(ids),
    release_candidates: [onlinePairReleases[0], { ...release("itunes", "12345", "full", ids.length), store: "JP" }],
  }), seen);
  await page.route("**/edition-evidence?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    requests.push(params);
    const title = params.get("store") === "JP" ? "Tokyo track title" : "Opening";
    return route.fulfill({ json: {
      release: params.get("release"),
      facts: {},
      tracks: [{ disc: 1, number: 1, duration: 133, title }],
      error: null,
    } });
  });
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  await page.getByTestId("compare-online-editions").click();
  const comparison = page.getByTestId("edition-match");
  await expect(comparison.getByTestId("edition-preview-release")).toContainText("iTunes");
  await expect(comparison.getByTestId("edition-tracklist")).toContainText("Tokyo track title");
  expect(requests.some((params) => params.get("release") === "itunes:12345" && params.get("store") === "JP")).toBe(true);
  expect(seen.posts).toHaveLength(0);
});

test("online comparison retains available evidence after one source fails", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  await mockLookup(page, () => ({ ...canned(ids), release_candidates: onlinePairReleases.slice(0, 2) }), seen);
  await page.route("**/edition-evidence?*", (route) => {
    const ref = new URL(route.request().url()).searchParams.get("release");
    return route.fulfill({ json: ref === "discogs:22"
      ? { release: ref, facts: {}, tracks: [], error: msg("Discogs unavailable") }
      : { release: ref, facts: { LABEL: "First Press" }, tracks: [{ disc: 1, number: 1, title: "Opening", duration: 133 }], error: null },
    });
  });
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  await page.getByTestId("compare-online-editions").click();
  const comparison = page.getByTestId("edition-match");
  await expect(comparison.getByRole("status").filter({ hasText: "Discogs unavailable" })).toContainText("Seconda edizione online · Discogs unavailable");
  await expect(comparison.getByTestId("edition-tracklist")).toContainText("Opening");
  await expect(comparison.getByTestId("edition-tracklist")).not.toContainText("Nessuna traccia in questa riga");
  await expect(comparison.getByTestId("edition-facts")).toContainText("MOON 023");
  await comparison.getByTestId("edition-confirm-first").click();
  await expect.poll(() => seen.gets.some((params) => params.get("release") === "musicbrainz:11" && params.get("mode") === "edition")).toBe(true);
  await expect(page.getByTestId("of-apply")).toBeDisabled();
  expect(seen.posts).toHaveLength(0);
});

test("choosing an edition lets users tick replacements independently", async ({ page, api }) => {
  const { album: a, ids } = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const expected = Object.fromEntries(ids.map((id) => [id, ["Local Records"]]));
  await mockLookup(page, (params) => {
    const data = canned(ids);
    if (params.get("mode") !== "edition") return data;
    return {
      ...data,
      chosen: "musicbrainz:22",
      fields: [data.fields[1]],
      differs: [
        {
          ...data.fields[0], release: "musicbrainz:22", value: "Edition Records", current: ["Local Records"],
          expected, severity: "info", reason: "value_differs",
        },
        {
          ...data.fields[0], tag: "DATE", release: "musicbrainz:22", value: "2020", current: ["2019"],
          expected: Object.fromEntries(ids.map((id) => [id, ["2019"]])), severity: "info", reason: "value_differs",
        },
      ],
    };
  }, seen);
  await page.route("**/edition-evidence?*", (route) => route.fulfill({ json: {
    release: "musicbrainz:22", facts: {}, tracks: [], error: null,
  } }));
  await page.route("**/online-fill/apply", (route) => route.fulfill({ status: 409, json: { detail: "Refresh the preview" } }));
  await page.goto(`/#/album/${a.id}?review=online_fill`);
  await page.getByTestId("compare-editions").click();
  await page.getByTestId("edition-candidate").selectOption("musicbrainz:22");
  await page.getByTestId("edition-confirm").click();
  const replacement = page.getByTestId("of-diff-row").filter({ hasText: "Edition Records" });
  await expect(replacement).toContainText("Local Records");
  await expect(replacement.getByTestId("of-diff-check")).not.toBeChecked();
  await expect(page.getByTestId("of-check")).not.toBeChecked();
  const originalDate = page.locator('[data-testid="of-row"][data-tag="ORIGINALDATE"]');
  await expect(originalDate).toContainText("Data della prima pubblicazione");
  const editionDate = page.locator('[data-testid="of-diff-row"][data-tag="DATE"]');
  await expect(editionDate).toContainText("Data di questa edizione");
  await expect(editionDate.getByTestId("of-diff-check")).not.toBeChecked();
  await expect(page.getByTestId("of-apply")).toBeDisabled();
  await replacement.getByTestId("of-diff-check").check();
  const post = page.waitForRequest((request) => request.method() === "POST" && request.url().endsWith("/online-fill/apply"));
  await page.getByTestId("of-apply").click();
  expect((await post).postDataJSON()).toEqual({
    release: "musicbrainz:22",
    edits: [{ tag: "LABEL", value: "Edition Records", track_ids: ids, source: "musicbrainz", replace: true, expected }],
  });
});

test("album draft requires explicit lookups, preserves choices and commits one revision", async ({page, api}) => {
  const {album: a, ids} = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const snapshot = { review_revision: "revision-1", saved_release: null };
  await mockLookup(page, (params) => ({
    ...canned(ids), ...snapshot, chosen: params.get("release") || "musicbrainz:11", errors: [],
  }), seen);
  const writes: unknown[] = [];
  let titles = 0;
  await page.route("**/api/albums/*/intl-titles?*", (route) => {
    titles++;
    return route.fulfill({ json: {
      ...snapshot, chosen: "musicbrainz:11", release_candidates: canned(ids).release_candidates,
      fields: [{ tag: "TITLE", intl_tag: "TITLE_INTL", current: "月", existing: null, track_ids: [ids[0]], candidates: [], recommended: null }],
      errors: [], sources: { discogs: "not_configured" },
    } });
  });
  await page.route("**/api/albums/*/metadata-review/apply", (route) => {
    writes.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: {detail: "Album changed"} });
  });
  await page.goto(`/#/album/${a.id}?review=online_fill&field=LABEL`);
  await expect(page.getByTestId("review-apply")).toBeEnabled();
  await page.getByTestId("review-international").click();
  await page.getByTestId("review-load-intl_titles").click();
  await page.getByTestId("intl-result").fill("Moon");
  await page.getByTestId("review-conflicts").click();
  await page.getByTestId("review-missing").click();
  await expect(page.getByTestId("of-check").first()).toBeChecked();
  expect(titles).toBe(1);
  expect(seen.gets).toHaveLength(1);
  await page.getByTestId("review-apply").click();
  await expect(page.getByTestId("review-confirmation")).toContainText("Moon");
  expect(writes).toHaveLength(0);
  await page.getByTestId("review-confirm").click();
  await expect(page.getByTestId("review-confirmation")).toContainText("Album changed");
  expect(writes).toEqual([{ revision: "revision-1", release: "musicbrainz:11", save_identity: false,
    edits: [{tag:"LABEL", value:"Moon Records", track_ids:ids, release:"musicbrainz:11", source:"musicbrainz"}],
    intl_edits: [{ tag:"TITLE", track_ids:[ids[0]], value:"Moon" }] }]);
  await page.keyboard.press("Escape");
  await page.getByTestId("of-release-select").selectOption("musicbrainz:22");
  await page.getByTestId("review-international").click();
  await expect(page.getByTestId("intl-result")).toHaveValue("Moon");
  await expect(page.getByTestId("intl-check")).not.toBeChecked();
  await expect(page.getByTestId("review-apply")).toBeDisabled();
});

test("album identity is provisional until explicitly saved without edits", async ({page, api}) => {
  const {album: a, ids} = await album(api);
  const seen = { gets: [] as URLSearchParams[], posts: [] as unknown[] };
  const writes: unknown[] = [];
  await mockLookup(page, (params) => ({
    ...canned(ids), review_revision: "revision-2", saved_release: null,
    chosen: params.get("release") || "musicbrainz:11", errors: [],
  }), seen);
  await page.route("**/api/albums/*/metadata-review/apply", (route) => {
    writes.push(route.request().postDataJSON());
    return route.fulfill({ json: { changeset: null, tags_written: 0, workspace: {} } });
  });
  const url = `/#/album/${a.id}?review=online_fill`;
  await page.goto(url);
  await page.getByTestId("of-release-select").selectOption("musicbrainz:22");
  await expect(page.getByTestId("review-save-identity")).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-panel")).toBeHidden();
  expect(writes).toEqual([]);
  await page.goto(url);
  await page.getByTestId("of-release-select").selectOption("musicbrainz:22");
  await page.getByTestId("review-save-identity").click();
  await expect(page.getByTestId("review-panel")).toBeHidden();
  expect(writes).toEqual([{ revision: "revision-2", release: "musicbrainz:22", save_identity: true, edits: [], intl_edits: [] }]);
});

test("edition markets persist and can be edited without losing the review", async ({ api, page }) => {
  const url = "/api/settings/general";
  const { edition_markets } = await api.json<{ edition_markets: object }>("get", url);
  try {
    await page.goto("/#/settings?tab=albums&section=online");
    const global = page.getByTestId("markets-global");
    for (const code of ["JP", "US", "IT"]) await global.getByRole("combobox").selectOption(code);
    const priorities = global.locator("[draggable=true] span");
    await expect(priorities).toHaveText(["1. JP", "2. US", "3. IT"]);
    await global.getByRole("button", { name: "Sposta prima US" }).press("Enter");
    await expect(priorities).toHaveText(["1. US", "2. JP", "3. IT"]);
    await page.getByText("Eccezioni per servizio").click();
    const discogs = page.getByTestId("markets-discogs");
    await expect(discogs.locator("li")).toHaveText(["1. US", "2. JP", "3. IT"]);
    await discogs.getByRole("checkbox").uncheck();
    await discogs.getByRole("button", { name: "Rimuovi US" }).click();
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(discogs.getByRole("checkbox")).not.toBeChecked();
    await expect(discogs.locator("[draggable=true] span")).toHaveText(["1. JP", "2. IT"]);
    const { album: a, ids } = await album(api);
    const body = canned(ids);
    await mockLookup(page, () => ({ ...body, release_candidates: [
      { ...body.release_candidates[0], country: "US" },
      { ...body.release_candidates[1], country: "JP", confidence: "full" },
    ] }), { gets: [], posts: [] });
    await page.goto(`/#/album/${a.id}?review=online_fill`);
    const panel = page.getByTestId("online-fill-review");
    const summary = panel.getByTestId("edition-market-summary");
    await expect(summary.locator("ol").first().locator("li")).toHaveText(["1. US", "2. JP", "3. IT"]);
    await panel.getByRole("button", { name: "Mostra tutte le edizioni trovate" }).click();
    await expect(panel.getByTestId("of-release-select").locator("option")).toHaveCount(2);
    const check = panel.getByTestId("of-row").filter({ hasText: "GENRE" }).getByTestId("of-check");
    await check.check();
    await panel.getByRole("button", { name: "Preferenze edizioni" }).click();
    const chips = global.locator("[draggable=true]");
    await chips.nth(1).dragTo(chips.first());
    await expect(priorities).toHaveText(["1. JP", "2. US", "3. IT"]);
    await panel.getByRole("button", { name: "Salva", exact: true }).click();
    await expect(panel.getByText(/Preferenze salvate/)).toBeVisible();
    await expect(check).toBeChecked();
    await expect(panel.getByTestId("of-release-select")).toHaveValue("musicbrainz:11");
    expect((await api.json<{ edition_markets: object }>("get",url)).edition_markets)
      .toEqual({ global: ["JP","US","IT"], discogs: ["JP","IT"] });
  } finally {
    await api.json("put", url, { edition_markets });
  }
});

test("Suzume editions follow global priority and strict mode excludes unlisted countries", async ({ api, page }) => {
  const url = "/api/settings/general";
  const { edition_markets } = await api.json<{ edition_markets: object }>("get", url);
  try {
    await api.json("put", url, { edition_markets: { global: ["US", "XW", "IT"] } });
    const { album: a, ids } = await album(api);
    const body = canned(ids);
    await mockLookup(page, () => ({ ...body, chosen: "itunes:44", release_candidates: [
      { ...release("musicbrainz", "11", "low", 29), country: "JP" },
      { ...release("musicbrainz", "22", "low", 29), country: "IT" },
      { ...release("discogs", "33", "low", 29), country: "Worldwide" },
      { ...release("itunes", "44", "low", 29), store: "US" },
      release("discogs", "55", "low", 29),
    ] }), { gets: [], posts: [] });
    await page.goto(`/#/album/${a.id}?review=online_fill`);
    const panel = page.getByTestId("online-fill-review");
    const options = panel.getByTestId("of-release-select").locator("option");
    const preferred = ["itunes:44", "discogs:33", "musicbrainz:22"];
    const values = () => options.evaluateAll(els => els.map(el => el.getAttribute("value")));
    await expect.poll(values).toEqual(preferred);
    await panel.getByRole("button", { name: "Mostra tutte le edizioni trovate" }).click();
    await expect(options).toHaveCount(5);
    await panel.getByRole("button", { name: "Preferenze edizioni" }).click();
    await panel.getByTestId("markets-strict").check();
    await panel.getByRole("button", { name: "Salva", exact: true }).click();
    await expect.poll(values).toEqual(preferred);
    await expect(panel.getByRole("button", { name: "Mostra tutte le edizioni trovate" })).toHaveCount(0);
    await page.reload();
    await expect.poll(values).toEqual(preferred);
  } finally {
    await api.json("put", url, { edition_markets });
  }
});
