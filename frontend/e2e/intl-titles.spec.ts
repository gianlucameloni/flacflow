import { type Page, type Route } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

// DESIGN 18.10: the international titles review. The lookup itself (iTunes, MusicBrainz, Discogs) is mocked at the
// API level with an answer shaped like the backend's; applying and dismissing go to the real backend.

interface Trk {
  id: number;
  tags: Record<string, string[]>;
}

const msg = (where: string) => ({ code: "intl.detail_bare", params: { where }, message: where });

/** The "Night Signals" sample album with a Japanese album name and three Japanese titles (RADWIMPS-like case). */
async function japaneseAlbum(api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album!.id}/tracks`);
  const ids = tracks.map((t) => t.id);
  const titles: Record<number, string> = { 0: "記憶を呼び起こす瀧", 1: "夢灯籠", 2: "前前前世" };
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((t, i) => ({
      track_id: t.id,
      ops: [
        { op: "set", key: "ALBUM", values: ["君の名は。"] },
        ...(titles[i] ? [{ op: "set", key: "TITLE", values: [titles[i]] }] : []),
      ],
    })),
  });
  return { album: album!, ids };
}

/** What `GET /api/albums/{id}/intl-titles` answers for it. */
function canned(ids: number[], opts: { empty?: boolean } = {}) {
  const field = (tag: string, track_ids: number[], current: string, candidates: unknown[], recommended: number | null) => ({
    tag, intl_tag: `${tag}_INTL`, track_ids, current, existing: null, candidates, recommended,
  });
  const cand = (value: string, source: string, kind: string, confidence = "full", note?: unknown) => ({
    value, source, kind, confidence, detail: msg(source), ...(note ? { note } : {}),
  });
  const release = (source: string, id: string, confidence: string) => ({
    source, id: `${source}:${id}`, title: "Your Name.", artist: "RADWIMPS", date: "2016-08-24", tracks: ids.length, confidence, detail: msg(source),
  });
  const fields = opts.empty
    ? [field("ALBUM", ids, "君の名は。", [], null), field("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [], null)]
    : [
        // Latin value: nothing to translate, not listed
        field("ARTIST", ids, "Yuki Tanaka", [], null),
        field("ALBUM", ids, "君の名は。", [cand("Your Name.", "itunes", "official"), cand("Your Name", "musicbrainz", "alias")], 0),
        field("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [cand("Evoking Memories", "itunes", "official")], 0),
        // a transliteration alone is never recommended
        field("TITLE", [ids[1]!], "夢灯籠", [cand("Yume Tourou", "musicbrainz", "transliteration")], null),
        // low confidence: shown, never preselected
        field("TITLE", [ids[2]!], "前前前世", [cand("Zenzenzense", "discogs", "translation", "low", "Probabile altra versione")], null),
      ];
  return {
    release_candidates: opts.empty ? [] : [release("itunes", "11", "full"), release("musicbrainz", "22", "low")],
    chosen: opts.empty ? null : "itunes:11",
    fields,
    errors: opts.empty ? [] : [{ source: "musicbrainz", error: "MusicBrainz non risponde" }],
    sources: { discogs: "not_configured" },
  };
}

async function mockLookup(page: Page, body: unknown, seen: { gets: string[]; posts: unknown[] }) {
  const handler = async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "GET" && url.pathname.endsWith("/intl-titles")) {
      seen.gets.push(url.search);
      // like the server: a release asked for becomes the chosen one
      const asked = url.searchParams.get("release");
      const b = body as { chosen: string | null; release_candidates: { id: string }[] };
      return route.fulfill({ json: asked && b.release_candidates.some((r) => r.id === asked) ? { ...b, chosen: asked } : body });
    }
    if (req.method() === "POST") seen.posts.push(req.postDataJSON());
    return route.fallback();
  };
  await page.route("**/api/albums/*/intl-titles*", handler);
  await page.route("**/api/albums/*/intl-titles/**", handler);
}

/** The Suggestions row of the album page: the intl_titles suggestion with its inline lookup. */
function suggestion(page: Page) {
  return page.getByTestId("status-suggestions").getByTestId("suggestion-item").filter({ hasText: "Titoli nella scrittura originale" });
}

/** Look up inline, then Review…; with `direct` (no match: the inline box has no Review…) the panel is opened by URL. */
async function openReviewFromNote(page: Page, albumId: number, direct = false) {
  await page.goto(direct ? `/#/album/${albumId}?review=intl_titles` : `/#/album/${albumId}`);
  if (!direct) {
    const row = suggestion(page);
    await expect(row).toHaveCount(1);
    await row.getByTestId("suggestion-lookup").click();
    await row.getByTestId("suggestion-review-open").click();
  }
  await expect(page).toHaveURL(/review=intl_titles/);
  const panel = page.getByTestId("review-panel");
  await expect(panel).toHaveAttribute("data-kind", "intl_titles");
  return panel;
}

test("the review lists the rows with their sources, preselects only the certain ones and applies them as one change", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);

  const panel = await openReviewFromNote(page, album.id);
  await expect(page.getByTestId("track-grid")).toBeVisible(); // a drawer: the grid stays

  // matched release: source, title, both confidence checks, the other candidates, the failing source, the Discogs hint
  const rel = panel.getByTestId("intl-release");
  await expect(rel).toContainText("iTunes");
  await expect(rel).toContainText("Your Name.");
  await expect(rel.locator('[data-ok="1"]')).toHaveCount(2);
  await expect(panel.getByTestId("intl-release-select").locator("option")).toHaveCount(2);
  await expect(panel.getByTestId("intl-errors")).toContainText("MusicBrainz: MusicBrainz non risponde");
  await expect(panel.getByTestId("intl-discogs-hint")).toContainText("Discogs non configurato");
  await expect(panel.getByTestId("intl-discogs-hint").getByRole("link")).toHaveAttribute("href", /settings\?tab=general/);

  // rows: the Latin artist is not listed; album + three Japanese titles are
  await expect(panel.getByTestId("intl-hidden")).toContainText("1 campo già in caratteri latini");
  const rows = panel.getByTestId("intl-row");
  await expect(rows).toHaveCount(4);
  const albumRow = rows.filter({ hasText: "君の名は。" }).first();
  await expect(albumRow.getByTestId("intl-recommended")).toContainText("Your Name.");
  await expect(albumRow.getByTestId("intl-recommended").getByTestId("intl-chip")).toHaveText("iTunes · titolo ufficiale");
  await expect(albumRow.getByTestId("intl-result")).toHaveValue("Your Name.");
  await expect(albumRow.getByTestId("intl-preview")).toHaveText("君の名は。 (Your Name.)");
  await expect(albumRow.getByTestId("intl-check")).toBeChecked();

  const evoking = rows.filter({ hasText: "記憶を呼び起こす瀧" });
  await expect(evoking.getByTestId("intl-check")).toBeChecked();
  await expect(evoking.getByTestId("intl-result")).toHaveValue("Evoking Memories");

  // transliteration only: shown with its (different) chip in the menu, never recommended nor checked
  const translit = rows.filter({ hasText: "夢灯籠" });
  await expect(translit.getByTestId("intl-check")).not.toBeChecked();
  await expect(translit.getByTestId("intl-result")).toHaveValue("");
  await expect(translit.getByTestId("intl-others").locator("option").nth(1)).toContainText("MusicBrainz · traslitterazione");

  // low confidence: unchecked, with its note
  const low = rows.filter({ hasText: "前前前世" });
  await expect(low.getByTestId("intl-check")).not.toBeChecked();
  await expect(low.getByTestId("intl-low-note")).toContainText("Bassa affidabilità");

  const apply = panel.getByTestId("intl-apply");
  await expect(apply).toHaveText("Applica selezionati (2)");

  // choosing a candidate from the menu fills the result and checks the row; typing a value checks a free row
  await translit.getByTestId("intl-others").selectOption({ index: 1 });
  await expect(translit.getByTestId("intl-result")).toHaveValue("Yume Tourou");
  await expect(translit.getByTestId("intl-check")).toBeChecked();
  await expect(apply).toHaveText("Applica selezionati (3)");
  await panel.getByTestId("intl-clear").click();
  await expect(apply).toBeDisabled();
  await panel.getByTestId("intl-accept-all").click();
  await expect(apply).toHaveText("Applica selezionati (2)"); // the recommended ones only
  await low.getByTestId("intl-result").fill("Zen Zen Zense");
  await expect(low.getByTestId("intl-check")).toBeChecked();
  await expect(apply).toHaveText("Applica selezionati (3)");
  await low.getByTestId("intl-check").uncheck();

  await apply.click();
  await expect.poll(() => seen.posts.length).toBe(1);
  expect(seen.posts[0]).toEqual({
    edits: [
      { tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "itunes" },
      { tag: "TITLE", track_ids: [ids[0]], value: "Evoking Memories", source: "itunes" },
    ],
  });
  await expect(page.getByText(`Titoli internazionali salvati (${ids.length + 1} tag)`)).toBeVisible();
  await expect(panel).toBeVisible(); // the panel stays open

  // the real backend stored them: the grid shows the *_INTL columns
  const tracks = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album.id}/tracks`);
  expect(tracks.tracks.find((t) => t.id === ids[0])!.tags["TITLE_INTL"]).toEqual(["Evoking Memories"]);
  expect(tracks.tracks.find((t) => t.id === ids[5])?.tags["ALBUM_INTL"]).toEqual(["Your Name."]);
  await expect(page.locator('[data-cell$=":tag:TITLE_INTL"]').first()).toContainText("Evoking Memories");
  await expect(page.locator('[data-cell$=":tag:ALBUM_INTL"]').first()).toContainText("Your Name.");
  expect(seen.gets.length).toBeGreaterThanOrEqual(1);
});

test("the album page after applying: the note stays for what is left and the stored values show in the side panel", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  await api.json("post", `/api/albums/${album.id}/intl-titles/apply`, {
    edits: [{ tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "itunes" }],
  });
  await page.goto(`/#/album/${album.id}?focus=ALBUM`);
  const field = page.getByTestId("field-ALBUM");
  await expect(field.getByTestId("intl-stored")).toContainText("Internazionale: Your Name.");
  // TITLE still has CJK text and no value, and the note is open: the chip is there
  await expect(page.getByTestId("field-TITLE").getByTestId("intl-chip-side")).toHaveText("Titolo internazionale disponibile");
  await expect(field.getByTestId("intl-chip-side")).toHaveCount(0);
  await field.getByTestId("intl-edit").click();
  await expect(page).toHaveURL(/review=intl_titles/);
});

test("the chip of the side panel opens the review", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);
  await page.goto(`/#/album/${album.id}?focus=ALBUM`);
  const chip = page.getByTestId("field-ALBUM").getByTestId("intl-chip-side");
  await expect(chip).toHaveText("Titolo internazionale disponibile");
  await expect(page.getByTestId("field-ARTIST").getByTestId("intl-chip-side")).toHaveCount(0); // Latin text
  expect(seen.gets).toHaveLength(0); // opening the album looks nothing up
  await chip.click();
  await expect(page).toHaveURL(/review=intl_titles/);
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");
  await expect(page.getByTestId("intl-row").first()).toBeVisible();
  expect(seen.gets).toHaveLength(1);
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-panel")).toBeHidden();
});

test("no match: the message, manual entry and Keep original titles (the note goes away)", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids, { empty: true }), seen);
  const panel = await openReviewFromNote(page, album.id, true);
  await expect(panel.getByTestId("intl-no-match")).toContainText("Nessun titolo internazionale trovato (iTunes, MusicBrainz)");

  // manual entry is still possible
  const row = panel.getByTestId("intl-row").filter({ hasText: "記憶を呼び起こす瀧" });
  await row.getByTestId("intl-result").fill("Memory Waterfall");
  await expect(row.getByTestId("intl-check")).toBeChecked();
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (1)");
  await row.getByTestId("intl-result").fill("");
  await expect(panel.getByTestId("intl-apply")).toBeDisabled();

  await panel.getByTestId("intl-keep-original-banner").click();
  await expect(panel).toBeHidden();
  await expect(page).not.toHaveURL(/review=/);
  const albums = await api.json<{ id: number; findings: { key: string; dismissed: boolean }[] }[]>("get", "/api/albums");
  expect(albums.find((a) => a.id === album.id)!.findings.find((f) => f.key === "intl_titles")!.dismissed).toBe(true);
  await expect(suggestion(page)).toHaveCount(0);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await expect(page.getByTestId("status-kept-item").filter({ hasText: "Titoli nella scrittura originale" })).toHaveCount(1);
});

test("the Export page says when a destination does not add the international titles", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  await api.json("post", `/api/albums/${album.id}/intl-titles/apply`, { edits: [{ tag: "ALBUM", track_ids: ids, value: "Your Name." }] });
  const [profile] = await api.json<{ id: number; mp3: { intl_titles?: string; enabled: boolean } }[]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile!.id}`, { ...profile, mp3: { ...profile!.mp3, enabled: true, intl_titles: "off" } });
  await page.goto("/#/export");
  await expect(page.getByTestId("intl-off-hint")).toContainText("I titoli internazionali non vengono aggiunti per MP3");
});

test("Suggestions row: not under Details, not counted, inline lookup, source change, apply recommended, Review…", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);
  await page.goto(`/#/album/${album.id}`);

  // its own row; a note: not in the pill, not in "to decide", not duplicated in Details > Notes
  const row = suggestion(page);
  await expect(page.getByTestId("status-suggestions")).toContainText("Suggerimenti");
  await expect(row).toHaveCount(1);
  await expect(page.getByTestId("status-pill")).not.toHaveText(/da decidere/);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await expect(page.getByTestId("album-details").getByText("Titoli nella scrittura originale")).toHaveCount(0);
  await expect(row.getByTestId("suggestion-lookup")).toHaveText("Cerca");
  expect(seen.gets).toHaveLength(0); // the network only on click

  await row.getByTestId("suggestion-lookup").click();
  const box = row.getByTestId("suggestion-intl");
  await expect(box.getByTestId("intl-release")).toContainText("Your Name.");
  await expect(box.getByTestId("intl-release")).toContainText("iTunes");
  await expect(box.getByTestId("intl-release").locator('[data-ok="1"]')).toHaveCount(2);
  expect(seen.gets).toHaveLength(1);
  await expect(box.getByTestId("suggestion-summary")).toHaveText("2 campi con un valore consigliato");
  await expect(box.getByTestId("suggestion-preview")).toHaveText("君の名は。 → 君の名は。 (Your Name.)");
  const groups = await box.getByTestId("suggestion-source").locator("optgroup").evaluateAll((els) => els.map((e) => e.getAttribute("label")));
  expect(groups).toEqual(["iTunes", "Discogs", "MusicBrainz"]);
  await expect(box.getByTestId("suggestion-source").locator("optgroup[label=Discogs] option")).toHaveText("non configurato");

  // changing the source asks again with release=
  await box.getByTestId("suggestion-source").selectOption("musicbrainz:22");
  await expect.poll(() => seen.gets.length).toBe(2);
  expect(decodeURIComponent(seen.gets[1]!)).toContain("release=musicbrainz:22");

  // Apply recommended: only the recommended rows (not the transliteration, not the low-confidence one)
  await box.getByTestId("suggestion-apply").click();
  await expect.poll(() => seen.posts.length).toBe(1);
  expect(seen.posts[0]).toEqual({
    edits: [
      { tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "itunes" },
      { tag: "TITLE", track_ids: [ids[0]], value: "Evoking Memories", source: "itunes" },
    ],
  });
  await expect(page.getByText(`Titoli internazionali salvati (${ids.length + 1} tag)`)).toBeVisible();

  // Review… opens the panel with the selected release
  await row.getByTestId("suggestion-review-open").click();
  await expect(page).toHaveURL(/review=intl_titles/);
  await expect(page).toHaveURL(/release=musicbrainz/);
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");
  await expect(page.getByTestId("intl-release-select")).toHaveValue("musicbrainz:22");
});

test("Suggestions row: no match and Keep original titles; a Keep as is moves it to Kept as is", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids, { empty: true }), seen);
  await page.goto(`/#/album/${album.id}`);
  const row = suggestion(page);
  await row.getByTestId("suggestion-lookup").click();
  await expect(row.getByTestId("suggestion-no-match")).toContainText("Nessun titolo internazionale trovato (iTunes, MusicBrainz)");
  // nothing found: the panel is still one click away for manual entry
  await row.getByTestId("suggestion-review-manual").click();
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-panel")).toHaveCount(0);
  if ((await row.getByTestId("suggestion-keep-original").count()) === 0) await row.getByTestId("suggestion-lookup").click();
  await row.getByTestId("suggestion-keep-original").click();
  await expect(row).toHaveCount(0);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await expect(page.getByTestId("status-kept-item").filter({ hasText: "Titoli nella scrittura originale" })).toHaveCount(1);
});

test("the album list shows the international titles badge: it opens the album page with the panel, and goes away when kept", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);
  await page.goto("/");
  const row = page.locator(`tr[data-album-id="${album.id}"]`);
  const badge = row.getByTestId("suggestion-badge");
  await expect(badge).toHaveCount(1);
  await expect(badge).toHaveAttribute("aria-label", "Titoli internazionali disponibili");
  expect(seen.gets).toHaveLength(0);
  await badge.click();
  await expect(page).toHaveURL(new RegExp(`/album/${album.id}\\?review=intl_titles`));
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");

  await api.json("post", `/api/albums/${album.id}/findings/intl_titles/dismiss`);
  await page.goto("/");
  await expect(page.locator(`tr[data-album-id="${album.id}"]`).getByTestId("suggestion-badge")).toHaveCount(0);
});
