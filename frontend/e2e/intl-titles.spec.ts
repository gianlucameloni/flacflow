import { type Locator, type Page, type Route } from "@playwright/test";
import type { ExportProfile, ExportRun } from "../src/api/types";
import { type Api, expect, test } from "./fixtures";

// DESIGN 18.10: the international titles review. The lookup itself (MusicBrainz, Discogs) is mocked at the
// API level with an answer shaped like the backend's; applying and dismissing go to the real backend.

interface Trk {
  id: number;
  tags: Record<string, string[]>;
}

const msg = (where: string) => ({ code: "intl.detail_bare", params: { where }, message: where });

/** The disambiguation fields of a release the API sends (all unknown by default). */
const relBase = {
  country: null, formats: [], label: null, catno: null, barcode: null, discogs_id: null,
  provides: null as unknown, date_checked: true, date_matches: true,
};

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
    ...relBase, source, id: `${source}:${id}`, title: "Your Name.", artist: "RADWIMPS", date: "2016-08-24", tracks: ids.length, confidence, detail: msg(source),
  });
  const fields = opts.empty
    ? [field("ALBUM", ids, "君の名は。", [], null), field("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [], null)]
    : [
        // Latin value: nothing to translate, not listed
        field("ARTIST", ids, "Yuki Tanaka", [], null),
        field("ALBUM", ids, "君の名は。", [cand("Your Name.", "musicbrainz", "official"), cand("Your Name", "musicbrainz", "alias")], 0),
        field("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [cand("Evoking Memories", "musicbrainz", "official")], 0),
        // a transliteration alone is never recommended
        field("TITLE", [ids[1]!], "夢灯籠", [cand("Yume Tourou", "musicbrainz", "transliteration")], null),
        // low confidence: shown, never preselected
        field("TITLE", [ids[2]!], "前前前世", [cand("Zenzenzense", "discogs", "translation", "low", "Probabile altra versione")], null),
      ];
  return {
    release_candidates: opts.empty ? [] : [release("musicbrainz", "11", "full"), release("musicbrainz", "22", "low")],
    chosen: opts.empty ? null : "musicbrainz:11",
    fields,
    errors: opts.empty ? [] : [{ source: "musicbrainz", error: "MusicBrainz non risponde" }],
    sources: { discogs: "not_configured" },
  };
}

async function mockLookup(page: Page, body: unknown | ((release: string | null) => unknown), seen: { gets: string[]; posts: unknown[] }) {
  const handler = async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.pathname.endsWith("/intl-titles")) {
      seen.gets.push(url.search);
      // like the server: a release asked for becomes the chosen one
      const asked = url.searchParams.get("release");
      const b = (typeof body === "function" ? (body as (r: string | null) => unknown)(asked) : body) as { chosen: string | null; release_candidates: { id: string }[] };
      return route.fulfill({ json: asked && b.release_candidates.some((r) => r.id === asked) ? { ...b, chosen: asked } : b });
    }
    if (req.method() === "POST" && url.pathname.endsWith("/apply")) seen.posts.push(req.postDataJSON());
    return route.fallback();
  };
  await page.route("**/api/albums/*/intl-titles*", handler);
  await page.route("**/api/albums/*/intl-titles/**", handler);
}

/** The Suggestions row of the album page: the intl_titles suggestion with its inline lookup. */
function suggestion(page: Page) {
  return page.getByTestId("suggestion-item").filter({ hasText: "Titoli nella scrittura originale" });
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

async function openExportPreview(row: Locator) {
  await row.waitFor();
  const toggle = row.getByTestId("intl-export-toggle");
  if (await toggle.count()) {
    const id = await toggle.getAttribute("aria-controls");
    await toggle.click();
    return row.page().locator(`[id="${id}"]`);
  }
  const preview = row.getByTestId("intl-export-preview");
  await preview.locator("summary").click();
  return preview;
}

function destination(preview: Locator, format: string) {
  return preview.locator(`[data-testid="intl-export-destination"][data-format="${format}"]`);
}

test("one name applies to solo, confirmed inline and multi-value artist credits with one undo", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const [solo, forward, reverse] = ids as [number, number, number];
  const person = "陣内一真";
  const alternate = "Kazuma Jinnouchi";
  const commaName = "星野, Inc.";
  const credit = (tag: "ARTIST" | "ALBUMARTIST", track_ids: number[], parts: string[]) => ({
    tag, track_ids, parts, original: parts.join(""), separators: [], international: [""],
  });
  const artistCredits = [
    credit("ARTIST", [solo], [person]),
    credit("ARTIST", [forward], [person, ", ", "RADWIMPS"]),
    credit("ARTIST", [reverse], ["RADWIMPS", ",  ", person]),
    credit("ALBUMARTIST", [solo, forward, reverse], [person, "、", "星野", ", ", "Inc."]),
    credit("ALBUMARTIST", [solo, forward, reverse], ["RADWIMPS"]),
  ];
  const albumartist = `${person}、${commaName}`;
  await api.json("post", "/api/tracks/edit", { items: [solo, forward, reverse].map((id, i) => ({
    track_id: id,
    ops: [
      { op: "set", key: "ARTIST", values: [artistCredits[i]!.original] },
      { op: "set", key: "ALBUMARTIST", values: [albumartist, "RADWIMPS"] },
    ],
  })) });
  const lookup = canned(ids, { empty: true });
  const lookupFields = artistCredits.map(({ tag, track_ids, original }) => ({
    tag, track_ids, intl_tag: `${tag}_INTL`, current: original, existing: null, candidates: [], recommended: null,
  }));
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, { ...lookup, fields: lookupFields, artist_credits: artistCredits }, seen);
  const panel = await openReviewFromNote(page, album.id, true);
  await expect(panel.getByTestId("intl-whole-credits")).toHaveAttribute("aria-pressed", "true");
  await expect(panel.getByTestId("intl-result")).toHaveCount(4);
  await panel.getByTestId("intl-individual-artists").click();
  await expect(panel.getByTestId("intl-artist-separator").and(panel.locator("[aria-pressed=true]"))).toHaveCount(0);

  const artistCredit = (original: string) => panel.getByTestId("intl-artist-credit").and(panel.locator(`[data-original="${original}"]`));
  for (const original of [artistCredits[1]!.original, artistCredits[2]!.original, albumartist]) {
    await artistCredit(original).getByTestId("intl-artist-separator").first().click();
  }
  await expect(artistCredit(albumartist).getByTestId("intl-artist-separator").last()).toHaveAttribute("aria-pressed", "false");
  const nameInput = panel.getByRole("textbox", { name: `Nome internazionale di ${person}`, exact: true });
  await expect(nameInput).toHaveCount(1);
  await nameInput.fill(alternate);
  await panel.getByRole("textbox", { name: `Nome internazionale di ${commaName}`, exact: true }).fill("Hoshino, Inc.");
  await expect(artistCredit(artistCredits[1]!.original).getByTestId("intl-artist-alternate")).toHaveText(`${alternate}, RADWIMPS`);
  await expect(artistCredit(albumartist).getByTestId("intl-artist-alternate")).toHaveText(`${alternate}、Hoshino, Inc.`);
  const forwardPreview = await openExportPreview(artistCredit(artistCredits[1]!.original));
  await expect(destination(forwardPreview, "flac").getByTestId("intl-export-ARTIST")).toHaveText(`${person} (${alternate}), RADWIMPS`);
  await expect(destination(forwardPreview, "flac").getByTestId("intl-export-ARTISTS").locator("div")).toHaveText([
    `${person} (${alternate})`, "RADWIMPS",
  ]);
  const reversePreview = await openExportPreview(artistCredit(artistCredits[2]!.original));
  await expect(destination(reversePreview, "flac").getByTestId("intl-export-ARTIST")).toHaveText(`RADWIMPS,  ${person} (${alternate})`);
  const albumPreview = await openExportPreview(artistCredit(albumartist));
  await expect(destination(albumPreview, "flac").getByTestId("intl-export-ALBUMARTIST").locator("div")).toHaveText([
    `${person} (${alternate})、${commaName} (Hoshino, Inc.), RADWIMPS`,
  ]);
  await expect(destination(albumPreview, "flac").getByTestId("intl-export-ALBUMARTISTS").locator("div")).toHaveText([
    `${person} (${alternate})`, `${commaName} (Hoshino, Inc.)`, "RADWIMPS",
  ]);
  await panel.getByTestId("intl-clear").click();
  await expect(nameInput).toHaveValue(alternate);
  await expect(panel.getByTestId("intl-apply")).toBeDisabled();
  await panel.getByRole("checkbox", { name: "Includi le modifiche ai singoli artisti" }).check();
  await panel.getByTestId("intl-apply").click();
  await expect(panel).toBeHidden();
  expect(seen.posts).toHaveLength(1);

  const readTracks = async () => (await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album.id}/tracks`)).tracks;
  const after = await readTracks();
  expect(after.find((track) => track.id === forward)!.tags.ARTIST).toEqual([`${person}, RADWIMPS`]);
  expect(after.find((track) => track.id === forward)!.tags.ARTIST_INTL).toEqual([`${alternate}, RADWIMPS`]);
  expect(after.find((track) => track.id === reverse)!.tags.ARTIST_INTL).toEqual([`RADWIMPS,  ${alternate}`]);
  expect(after.find((track) => track.id === solo)!.tags.ALBUMARTIST_INTL).toEqual([`${alternate}、Hoshino, Inc.`, "RADWIMPS"]);
  await page.getByTestId("toast").filter({ hasText: "Titoli internazionali salvati" }).getByTestId("toast-action").click();
  await expect.poll(async () => (await readTracks()).find((track) => track.id === forward)!.tags.ARTIST_INTL).toBeUndefined();
  expect((await readTracks()).find((track) => track.id === solo)!.tags.ALBUMARTIST).toEqual([albumartist, "RADWIMPS"]);
});

test("the review lists the rows with their sources, preselects only the certain ones and applies them as one change", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);

  const panel = await openReviewFromNote(page, album.id);
  await expect(page.getByTestId("track-grid")).toBeVisible(); // a drawer: the grid stays

  // matched release: source, title, both confidence checks, the other candidates, the failing source, the Discogs hint
  const rel = panel.getByTestId("intl-release");
  await expect(rel).toContainText("MusicBrainz");
  await expect(rel).toContainText("Your Name.");
  await expect(rel.locator('[data-ok="1"]')).toHaveCount(2);
  await expect(panel.getByTestId("intl-release-select")).toBeHidden();
  await panel.getByTestId("intl-change-release").click();
  await expect(panel.getByTestId("intl-release-select").locator("option")).toHaveCount(2);
  await expect(panel.getByTestId("intl-errors")).toContainText("MusicBrainz: MusicBrainz non risponde");
  await expect(panel.getByTestId("intl-discogs-hint")).toContainText("Discogs non configurato");
  await expect(panel.getByTestId("intl-discogs-hint").getByRole("link")).toHaveAttribute("href", /settings\?tab=albums&section=online/);

  // rows: the Latin artist is not listed; album + three Japanese titles are
  await expect(panel.getByTestId("intl-hidden")).toContainText("1 campo già in caratteri latini");
  const rows = panel.getByTestId("intl-row");
  await expect(panel.getByRole("columnheader", { name: "Spazio di lavoro · *_INTL" })).toHaveCount(1);
  await expect(rows).toHaveCount(4);
  const albumRow = rows.filter({ hasText: "君の名は。" }).first();
  await expect(albumRow.getByTestId("intl-recommended")).toContainText("Your Name.");
  await expect(albumRow.getByTestId("intl-chip")).toHaveText("MusicBrainz · titolo ufficiale");
  await expect(albumRow.getByTestId("intl-result")).toHaveValue("Your Name.");
  const preview = await openExportPreview(albumRow);
  await expect(preview.getByTestId("intl-export-destination").filter({ visible: true })).toHaveCount(2);
  await expect(preview.getByTestId("intl-export-ALBUM").filter({ visible: true })).toHaveText(["君の名は。 (Your Name.)", "君の名は。 (Your Name.)"]);
  await expect(albumRow.getByTestId("intl-check")).toBeChecked();

  const evoking = rows.filter({ hasText: "記憶を呼び起こす瀧" });
  await expect(evoking.getByTestId("intl-check")).toBeChecked();
  await expect(evoking.getByTestId("intl-result")).toHaveValue("Evoking Memories");

  // A transliteration alone is visible, with its source and a manual action.
  const translit = rows.filter({ hasText: "夢灯籠" });
  await expect(translit.getByTestId("intl-check")).not.toBeChecked();
  await expect(translit.getByTestId("intl-result")).toHaveValue("");
  await expect(translit.getByTestId("intl-chip")).toContainText("MusicBrainz · traslitterazione");

  // low confidence: unchecked, with its note
  const low = rows.filter({ hasText: "前前前世" });
  await expect(low.getByTestId("intl-check")).not.toBeChecked();
  await expect(low.getByTestId("intl-low-note")).toContainText("Bassa affidabilità");

  const apply = panel.getByTestId("intl-apply");
  await expect(apply).toHaveText("Applica selezionati (2)");

  // Using a suggestion or typing a name selects the edit.
  await translit.getByTestId("intl-use").press("Enter");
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
      { tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "musicbrainz" },
      { tag: "TITLE", track_ids: [ids[0]], value: "Evoking Memories", source: "musicbrainz" },
    ],
  });
  await expect(page.getByText(`Titoli internazionali salvati (${ids.length + 1} tag)`)).toBeVisible();
  await expect(panel).toBeHidden(); // a successful apply closes the dialog (the toast carries Undo)
  await expect(page).not.toHaveURL(/review=/);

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
    edits: [{ tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "musicbrainz" }],
  });
  await page.goto(`/#/album/${album.id}?focus=ALBUM`);
  const field = page.getByTestId("field-ALBUM");
  await expect(field.getByTestId("intl-stored")).toContainText("Internazionale: Your Name.");
  await expect(field.getByTestId("intl-chip-side")).toHaveCount(0);
  // TITLE (a track field: select a track) still has CJK text and no value, and the note is open: the chip is there
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(page.getByTestId("field-TITLE").getByTestId("intl-chip-side")).toHaveText("Titolo internazionale disponibile");
  await page.getByTestId("deselect").click();
  await expect(page.getByTestId("side-panel")).toHaveAttribute("data-mode", "album");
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
  await expect(panel.getByTestId("intl-no-match")).toContainText("Nessun titolo internazionale trovato (MusicBrainz)");

  // manual entry is still possible
  const row = panel.getByTestId("intl-row").filter({ hasText: "記憶を呼び起こす瀧" });
  await row.getByTestId("intl-result").fill("Memory Waterfall");
  await expect(row.getByTestId("intl-check")).toBeChecked();
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (1)");
  await row.getByTestId("intl-result").fill("");
  await expect(panel.getByTestId("intl-apply")).toBeDisabled();

  await panel.getByTestId("intl-keep-original").click();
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

test("Suggestions row: in the To review strip, not in Album info, not counted, inline lookup, source change, apply recommended, Review…", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);
  await page.goto(`/#/album/${album.id}`);

  // its own row; a note: not in the pill, not in "to decide", not duplicated in Album info
  const row = suggestion(page);
  await expect(row).toContainText("suggerimento");
  await expect(row).toHaveCount(1);
  await expect(page.getByTestId("strip-head")).not.toHaveText(/Da rivedere \(\d+\)/); // a suggestion is not counted
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await expect(page.getByTestId("album-details").getByText("Titoli nella scrittura originale")).toHaveCount(0);
  await page.keyboard.press("Escape"); // close the Album info popover: on a narrow viewport it can cover the row
  await expect(row.getByTestId("suggestion-lookup")).toHaveText("Cerca");
  expect(seen.gets).toHaveLength(0); // the network only on click

  await row.getByTestId("suggestion-lookup").click();
  const box = row.getByTestId("suggestion-intl");
  await expect(box.getByTestId("intl-release")).toContainText("Your Name.");
  await expect(box.getByTestId("intl-release")).toContainText("MusicBrainz");
  await expect(box.getByTestId("intl-release").locator('[data-ok="1"]')).toHaveCount(2);
  expect(seen.gets).toHaveLength(1);
  await expect(box.getByTestId("suggestion-summary")).toHaveText("2 campi con un valore consigliato");
  await expect(box.getByTestId("suggestion-preview")).toHaveText("ALBUM_INTL Your Name.");
  const groups = await box.getByTestId("suggestion-source").locator("optgroup").evaluateAll((els) => els.map((e) => e.getAttribute("label")));
  expect(groups).toEqual(["MusicBrainz", "Discogs"]);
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
      { tag: "ALBUM", track_ids: ids, value: "Your Name.", source: "musicbrainz" },
      { tag: "TITLE", track_ids: [ids[0]], value: "Evoking Memories", source: "musicbrainz" },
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
  await expect(row.getByTestId("suggestion-no-match")).toContainText("Nessun titolo internazionale trovato (MusicBrainz)");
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

// ---- review fixes: edition details, the picked release drives the suggestions, toe, Keep original titles is reversible

const provides = (album: boolean, artist: boolean, tracks: number | null, total: number) => ({ album, artist, tracks, tracks_total: total });

/** Three editions that look alike by title/artist/year/tracks only: the facts tell them apart. */
function editions(ids: number[], opts: { discogsTracks?: number } = {}) {
  const r = (source: string, id: string, extra: Record<string, unknown>) => ({
    ...relBase, source, id: `${source}:${id}`, title: "Your Name.", artist: "RADWIMPS", date: "2016-08-24", tracks: ids.length,
    confidence: "full", detail: msg(source), ...extra,
  });
  return [
    r("musicbrainz", "11", { country: "United States", formats: [{ name: "digital", qty: 1 }], provides: provides(true, false, 3, ids.length) }),
    r("discogs", "21", {
      country: "Japan", formats: [{ name: "cd", qty: 1 }], label: "Toy's Factory", catno: "TFCC-86001", discogs_id: "21",
      provides: provides(true, true, opts.discogsTracks ?? 3, ids.length),
    }),
    r("discogs", "22", {
      country: "Japan", formats: [{ name: "vinyl", qty: 2 }], label: "Toy's Factory", catno: "TFJC-1", discogs_id: "22",
      provides: provides(true, true, opts.discogsTracks ?? 3, ids.length),
    }),
    r("musicbrainz", "m1", { country: "JP", formats: [{ name: "cd", qty: 1 }], barcode: "4988000000", provides: provides(false, false, null, ids.length) }),
  ];
}

const cand = (value: string, source: string, kind: string, extra: Record<string, unknown> = {}) => ({
  value, source, kind, confidence: "full", detail: msg(source), ...extra,
});
const fld = (tag: string, track_ids: number[], current: string, candidates: unknown[], recommended: number | null) => ({
  tag, intl_tag: `${tag}_INTL`, track_ids, current, existing: null, candidates, recommended,
});

test("editions that look alike show what tells them apart, and what each one provides", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const rels = editions(ids);
  await mockLookup(page, { release_candidates: rels, chosen: "musicbrainz:11", fields: [fld("ALBUM", ids, "君の名は。", [cand("Your Name.", "musicbrainz", "official")], 0)], errors: [], sources: { discogs: "ok" } }, seen);
  const panel = await openReviewFromNote(page, album.id);
  await panel.getByTestId("intl-change-release").click();
  const labels = await panel.getByTestId("intl-release-select").locator("option").allTextContents();
  expect(labels).toHaveLength(4);
  expect(new Set(labels).size).toBe(4);
  expect(labels[0]).toContain("United States");
  expect(labels[0]).toContain("Digitale");
  expect(labels[1]).toContain("Discogs · Your Name. — RADWIMPS (2016)");
  expect(labels[1]).toContain("Giappone".length ? "Japan" : "");
  expect(labels[1]).toContain("CD · Toy's Factory TFCC-86001 · Discogs n. 21");
  expect(labels[1]).toContain("album ✓ · artista ✓ · brani 3/6");
  expect(labels[2]).toContain("2×Vinile");
  expect(labels[3]).toContain("codice a barre 4988000000");
  expect(labels[3]).toContain("brani ?"); // MusicBrainz: tracklist not read until picked
  // the matched-release header shows the same facts
  await expect(panel.getByTestId("intl-release")).toContainText("United States");
  await expect(panel.getByTestId("intl-provides")).toHaveText("Nomi internazionali disponibili · album ✓ · artista ✗ · brani 3/6");
});

test("picking a Discogs release puts its values first, preselected, and keeps the others as other names", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const rels = editions(ids);
  const body = (release: string | null) => {
    const picked = release === "discogs:21";
    const official = cand("Evoking Memories", "musicbrainz", "official");
    const discogs = cand("Memories Awakened", "discogs", "translation", { chosen: true });
    return {
      release_candidates: rels, chosen: picked ? "discogs:21" : "musicbrainz:11", errors: [], sources: { discogs: "ok" },
      fields: [
        picked
          ? fld("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [discogs, official], 0)
          : fld("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [official, { ...discogs, chosen: undefined }], 0),
      ],
    };
  };
  await mockLookup(page, body, seen);
  const panel = await openReviewFromNote(page, album.id);
  const row = panel.getByTestId("intl-row").first();
  await expect(row.getByTestId("intl-result")).toHaveValue("Evoking Memories");
  const before = seen.gets.length; // the inline lookup and the panel each asked once
  await panel.getByTestId("intl-change-release").click();
  await panel.getByTestId("intl-release-select").selectOption("discogs:21");
  await expect.poll(() => seen.gets.length).toBe(before + 1);
  expect(decodeURIComponent(seen.gets[before]!)).toContain("release=discogs:21");
  await expect(row.getByTestId("intl-result")).toHaveValue("Memories Awakened");
  await expect(row.getByTestId("intl-chip")).toHaveText("Discogs · edizione occidentale");
  await expect(row.getByTestId("intl-check")).toBeChecked();
  // the MusicBrainz name stays available in «Altri nomi»
  const others = row.getByTestId("intl-others");
  await expect(others.locator("option")).toHaveCount(2);
  await expect(others.locator("option").nth(1)).toContainText("Evoking Memories");
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (1)");
});

test("a release without Latin track titles says so once instead of a column of empty suggestions", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const rels = editions(ids, { discogsTracks: 0 });
  await mockLookup(
    page,
    {
      release_candidates: rels, chosen: "discogs:21", errors: [], sources: { discogs: "ok" },
      fields: [
        fld("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [], null),
        fld("TITLE", [ids[1]!], "夢灯籠", [], null),
      ],
    },
    seen,
  );
  const panel = await openReviewFromNote(page, album.id, true);
  await expect(panel.getByTestId("intl-no-latin-tracks")).toHaveText(
    "Questa uscita non ha titoli dei brani in caratteri latini (fonte: Discogs). Scegli un'altra uscita o inseriscili a mano.",
  );
  await expect(panel.getByTestId("intl-provides")).toHaveText("Nomi internazionali disponibili · album ✓ · artista ✓ · brani 0/6");
  await expect(panel.getByTestId("intl-row").first()).toBeHidden(); // folded: not a column of empty suggestions
  await panel.getByTestId("intl-track-details").locator("summary").click();
  await expect(panel.getByTestId("intl-row").first()).toBeVisible(); // but still there to type into
  await panel.getByTestId("intl-row").first().getByTestId("intl-result").fill("Memory Waterfall");
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (1)");
});

test("an album without DATE: the matched release says the date was not checked", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const rels = editions(ids).map((r) => ({ ...r, date_checked: false }));
  await mockLookup(page, { release_candidates: rels, chosen: "musicbrainz:11", fields: [fld("ALBUM", ids, "君の名は。", [cand("Your Name.", "musicbrainz", "official")], 0)], errors: [], sources: { discogs: "ok" } }, seen);
  await page.goto(`/#/album/${album.id}`);
  const row = suggestion(page);
  await row.getByTestId("suggestion-lookup").click();
  const box = row.getByTestId("suggestion-intl");
  await expect(box.getByTestId("intl-date-unchecked")).toHaveText("data di uscita: non verificata (nessun tag DATE)");
  await expect(box.getByTestId("intl-release").locator('[data-ok="0"]')).toHaveCount(0);
  await expect(box.getByTestId("intl-release").locator('[data-ok="1"]')).toHaveCount(1); // the track count
});

test("tracklist evidence keeps a date mismatch visible on a confirmed release", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const release = {
    ...editions(ids)[0], id: "itunes:12345", source: "itunes", date_matches: false, tracklist_matches: true,
  };
  await mockLookup(page, {
    release_candidates: [release], chosen: release.id,
    fields: [fld("ALBUM", ids, "君の名は。", [cand("Your Name.", "itunes", "official")], 0)],
    errors: [], sources: { discogs: "not_configured", itunes: "ok" },
  }, seen);
  const panel = await openReviewFromNote(page, album.id);
  const evidence = panel.getByTestId("intl-confidence");
  await expect(evidence.locator('[data-ok="0"]')).toHaveText("La data di uscita è diversa");
  await expect(evidence.locator('[data-ok="1"]')).toHaveText(["Il numero di tracce coincide", "Posizione e durata delle tracce coincidono"]);
  await expect(panel.getByTestId("intl-check").first()).toBeChecked();
});

/** toe «For Long Tomorrow»: the album is already Latin, only the tracks are Japanese. */
async function latinAlbumJapaneseTracks(api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album!.id}/tracks`);
  const titles = ["回想増えた", "昨夜", "去る"];
  await api.json("post", "/api/tracks/edit", {
    items: tracks.slice(0, 3).map((t, i) => ({ track_id: t.id, ops: [{ op: "set", key: "TITLE", values: [titles[i]!] }] })),
  });
  return { album: album!, ids: tracks.slice(0, 3).map((t) => t.id), all: tracks.map((t) => t.id) };
}

test("toe: Latin album, Japanese tracks, official MusicBrainz titles: every track row is preselected and the other names stay available", async ({ page, api }) => {
  const { album, ids, all } = await latinAlbumJapaneseTracks(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const mk = (n: number, id: string) => ({ ...relBase, source: "musicbrainz", id: `musicbrainz:${id}`, title: "For Long Tomorrow", artist: "toe", date: "2013-10-16", tracks: n, confidence: "full", detail: msg("MusicBrainz"), provides: provides(false, false, 3, n) });
  await mockLookup(
    page,
    {
      release_candidates: [mk(all.length, "9")], chosen: "musicbrainz:9", errors: [], sources: { discogs: "not_configured" },
      fields: [
        fld("ALBUM", all, "Night Signals", [], null),
        fld("TITLE", [ids[0]!], "回想増えた", [cand("New Reminiscences", "musicbrainz", "official"), cand("Reminiscence Grew", "musicbrainz", "alias")], 0),
        fld("TITLE", [ids[1]!], "昨夜", [cand("Last Night", "musicbrainz", "official")], 0),
        fld("TITLE", [ids[2]!], "去る", [cand("Leave", "musicbrainz", "official")], 0),
      ],
    },
    seen,
  );
  const panel = await openReviewFromNote(page, album.id);
  const rows = panel.getByTestId("intl-row");
  await expect(rows).toHaveCount(3);
  for (let i = 0; i < 3; i++) {
    await expect(rows.nth(i).getByTestId("intl-recommended")).toBeVisible();
    await expect(rows.nth(i).getByTestId("intl-check")).toBeChecked();
  }
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (3)");
  // more than one candidate: «Altri nomi» is there next to the recommended value; with one it is not
  await expect(rows.nth(0).getByTestId("intl-others")).toContainText("Altri nomi (1)");
  await expect(rows.nth(1).getByTestId("intl-others")).toHaveCount(0);
  await panel.getByTestId("intl-apply").click();
  await expect.poll(() => seen.posts.length).toBe(1);
  expect((seen.posts[0] as { edits: unknown[] }).edits).toHaveLength(3);
});

test("Keep original titles is reversible: Kept as is › Restore brings the suggestion back; Advanced tools › Open a step › International titles… works even when kept", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, canned(ids), seen);
  const panel = await openReviewFromNote(page, album.id);
  await expect(panel.getByTestId("intl-keep-original")).toHaveAttribute("title", /Info album › Lasciate così/);
  await panel.getByTestId("intl-keep-original").click();
  await expect(panel).toBeHidden();
  await expect(suggestion(page)).toHaveCount(0);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  const kept = page.getByTestId("status-kept-item").filter({ hasText: "Titoli nella scrittura originale" });
  await expect(kept).toHaveCount(1);
  await page.keyboard.press("Escape"); // Album info is a modal dialog

  // still reachable: Advanced tools › Open a step › International titles…, the finding stays kept
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-direct").click();
  await page.getByTestId("intl-titles-menu").click();
  await expect(page).toHaveURL(/review=intl_titles/);
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");
  await expect(page.getByTestId("intl-row").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-panel")).toHaveCount(0);
  await expect(suggestion(page)).toHaveCount(0);

  // the album list: select the album, Advanced tools › Open a step › International titles…
  await page.goto("/");
  await page.locator(`tr[data-album-id="${album.id}"]`).getByRole("checkbox").check();
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-direct").click();
  await page.getByTestId("intl-titles-menu").click();
  await expect(page).toHaveURL(new RegExp(`/album/${album.id}\\?review=intl_titles`));
  await expect(page.getByTestId("review-panel")).toHaveAttribute("data-kind", "intl_titles");

  // Restore
  await page.goto(`/#/album/${album.id}`);
  if ((await page.getByTestId("album-details").count()) === 0) await page.getByTestId("details-toggle").click();
  await page.getByTestId("status-kept-item").filter({ hasText: "Titoli nella scrittura originale" }).getByTestId("finding-restore").click();
  await expect(suggestion(page)).toHaveCount(1);
  await expect(page.getByTestId("status-kept-item").filter({ hasText: "Titoli nella scrittura originale" })).toHaveCount(0);
});

test("Advanced tools has no International titles… entry for an album without CJK text", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("more-button").click();
  await expect(page.getByRole("menuitem", { name: "Cerca i testi…" })).toBeVisible();
  await page.getByTestId("advanced-direct").click();
  await expect(page.getByTestId("intl-titles-menu")).toHaveCount(0);
});

test("a stored value is kept over an automatic recommendation, but not over the release the user picked", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const rels = editions(ids);
  const body = (release: string | null) => {
    const picked = release === "discogs:21";
    const f = fld("TITLE", [ids[0]!], "記憶を呼び起こす瀧", [cand("Memories Awakened", picked ? "discogs" : "musicbrainz", picked ? "translation" : "official", picked ? { chosen: true } : {})], 0);
    return { release_candidates: rels, chosen: picked ? "discogs:21" : "musicbrainz:11", errors: [], sources: { discogs: "ok" }, fields: [{ ...f, existing: "Old Name" }] };
  };
  await mockLookup(page, body, seen);
  const panel = await openReviewFromNote(page, album.id);
  const row = panel.getByTestId("intl-row").first();
  await expect(row.getByTestId("intl-result")).toHaveValue("Old Name");
  await expect(row.getByTestId("intl-check")).not.toBeChecked();
  await panel.getByTestId("intl-change-release").click();
  await panel.getByTestId("intl-release-select").selectOption("discogs:21");
  await expect(row.getByTestId("intl-result")).toHaveValue("Memories Awakened");
  await expect(row.getByTestId("intl-check")).toBeChecked();
  await expect(panel.getByTestId("intl-apply")).toHaveText("Applica selezionati (1)");
});

test("community tracklists remain visible and require an explicit choice", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  const id = "328bfeb4-e99d-48e5-84ae-87c8ddf020a2";
  const variant = cand("Yume Tourou", "musicbrainz", "pseudo_release", { release: `musicbrainz:${id}` });
  await mockLookup(page, {
    release_candidates: editions(ids, { discogsTracks: 0 }), chosen: "discogs:21", errors: [], sources: { discogs: "ok" },
    fields: [fld("TITLE", [ids[0]!], "夢灯籠", [variant], null)],
  }, seen);
  const panel = await openReviewFromNote(page, album.id);
  const row = panel.getByTestId("intl-row").first();
  await expect(row).toBeVisible();
  await expect(row.getByTestId("intl-check")).not.toBeChecked();
  await expect(row.getByTestId("intl-low-note")).toHaveCount(0);
  await row.getByTestId("intl-use").click();
  await expect(row.getByTestId("intl-check")).toBeChecked();
  await expect(row.getByRole("link")).toHaveAttribute("href", `https://musicbrainz.org/release/${id}`);
});

test("the saved title preference keeps alternate forms available for manual review", async ({ page, api }) => {
  const { album, ids } = await japaneseAlbum(api);
  try {
    await page.goto("/#/settings?tab=albums&section=online");
    const preference = page.getByTestId("intl-preference");
    await expect(preference).toHaveValue("automatic");
    await preference.selectOption("prefer_transliteration");
    await expect(page.getByTestId("intl-settings")).toContainText("Haru no Uta");
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(preference).toHaveValue("prefer_transliteration");

    const romanized = cand("Haru no Uta", "musicbrainz", "pseudo_release", { romanized: true });
    const official = cand("Spring Song", "musicbrainz", "official");
    const weak = cand("Yume Tourou", "musicbrainz", "pseudo_release", { romanized: true, confidence: "low" });
    const seen = { gets: [] as string[], posts: [] as unknown[] };
    await mockLookup(page, {
      release_candidates: editions(ids),
      chosen: "musicbrainz:11",
      errors: [],
      sources: { discogs: "ok" },
      fields: [
        fld("TITLE", [ids[0]!], "春の歌", [romanized, official], 0),
        fld("TITLE", [ids[1]!], "夢灯籠", [weak], null),
      ],
    }, seen);
    const panel = await openReviewFromNote(page, album.id);
    await expect(panel.getByTestId("intl-row").first().getByTestId("intl-chip")).toHaveText("MusicBrainz · scaletta romanizzata dalla community");
    expect(seen.gets.every((query) => !new URLSearchParams(query).get("release"))).toBe(true);
    const rows = panel.getByTestId("intl-row");
    await expect(rows.nth(1).getByTestId("intl-check")).not.toBeChecked();
    await rows.first().getByTestId("intl-others").selectOption({ label: "Spring Song — MusicBrainz · titolo ufficiale" });
    await expect(rows.first().getByTestId("intl-result")).toHaveValue("Spring Song");
  } finally {
    await api.json("put", "/api/settings/general", { intl_preference: "automatic" });
  }
});

test("one grid aligns names and controls across groups and stacks them on mobile", async ({ api, page }) => {
  const { album, ids } = await japaneseAlbum(api);
  await mockLookup(page, canned(ids), { gets: [], posts: [] });
  const panel = await openReviewFromNote(page, album.id, true);
  const rows = panel.getByTestId("intl-row");
  await expect(rows).toHaveCount(4);
  await page.setViewportSize({ width: 1512, height: 900 });
  const columns = await rows.evaluateAll((elements) => elements.map((row) => [...row.children].map((cell) => cell.getBoundingClientRect().x)));
  for (const row of columns) expect(row).toEqual(columns[0]);
  const deltas = await rows.evaluateAll((elements) => elements.flatMap((row) => {
    const center = (selector: string) => {
      const rect = row.querySelector(selector)!.getBoundingClientRect();
      return rect.y + rect.height / 2;
    };
    return ['[data-testid="intl-check"]', '[data-testid="intl-current"]', '.intl-name-primary', '[data-testid="intl-export-toggle"]']
      .map((selector) => Math.abs(center(selector) - center('[data-testid="intl-result"]')));
  }));
  expect(Math.max(...deltas)).toBeLessThan(3);
  for (const width of [900, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const layout = await rows.evaluateAll((elements) => elements.map((row) => {
      const input = row.querySelector('[data-testid="intl-result"]')!.getBoundingClientRect();
      const original = row.querySelector('[data-testid="intl-current"]')!.getBoundingClientRect();
      return [input.y > original.y, input.right <= row.getBoundingClientRect().right];
    }));
    expect(layout.flat().every(Boolean)).toBe(true);
    expect(await panel.locator('[data-dialog-body]').evaluate((body) => body.scrollWidth === body.clientWidth)).toBe(true);
  }
  await rows.first().getByTestId("intl-export-toggle").press("Enter");
  await expect(rows.first().getByTestId("intl-export-toggle")).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
});

test("export preview uses saved destination settings and follows the selected track edits", async ({ api, page }) => {
  const { album, ids } = await japaneseAlbum(api);
  const [profile] = await api.json<[ExportProfile]>("get", "/api/export-profiles");
  const profileUrl = `/api/export-profiles/${profile.id}`;
  const flac = { ...profile.flac, intl_titles: "intl" };
  const mp3 = { ...profile.mp3, intl_titles: "compose_both" };
  await api.json("put", profileUrl, { ...profile, flac, mp3 });
  await mockLookup(page, canned(ids), { gets: [], posts: [] });
  const previewRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/intl-titles/export-preview")) previewRequests.push(request.url());
  });
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.setViewportSize({ width: 1280, height: 900 });
  const panel = await openReviewFromNote(page, album.id, true);
  const row = panel.locator('[data-testid="intl-row"][data-current="記憶を呼び起こす瀧"]');
  await expect(row.getByTestId("intl-result")).toHaveValue("Evoking Memories");
  await expect(panel.getByRole("columnheader", { name: "Workspace · *_INTL" })).toHaveCount(1);
  expect(previewRequests).toHaveLength(0);
  const preview = await openExportPreview(row);
  const flacRow = destination(preview, "flac");
  const mp3Row = destination(preview, "mp3");
  await expect(flacRow.getByTestId("intl-export-TITLE")).toHaveText("Evoking Memories");
  await expect(flacRow.getByTestId("intl-export-TITLE_ORIGINAL")).toHaveText("Omitted");
  await expect(flacRow.getByTestId("intl-export-TITLE_INTL")).toHaveText("Omitted");
  await expect(mp3Row.getByTestId("intl-export-TITLE")).toHaveText("記憶を呼び起こす瀧 (Evoking Memories)");
  await expect(mp3Row.getByTestId("intl-export-TITLE_ORIGINAL")).toHaveText("記憶を呼び起こす瀧");
  await expect(mp3Row.getByTestId("intl-export-TITLE_INTL")).toHaveText("Evoking Memories");
  await expect(flacRow).toBeInViewport({ ratio: 1 });
  await expect(mp3Row).toBeInViewport({ ratio: 1 });
  await expect.poll(() => mp3Row.evaluate((element) => {
    const footer = element.closest("dialog")!.querySelector("[data-dialog-footer]")!;
    return element.getBoundingClientRect().bottom <= footer.getBoundingClientRect().top;
  })).toBe(true);

  await row.getByTestId("intl-result").fill("Memories Awakened");
  await expect(flacRow.getByTestId("intl-export-TITLE")).toHaveText("Memories Awakened");
  await expect(mp3Row.getByTestId("intl-export-TITLE_INTL")).toHaveText("Memories Awakened");
  await row.getByTestId("intl-check").uncheck();
  await expect(preview.getByTestId("intl-export-destination").filter({ visible: true })).toHaveCount(2);
  await expect(preview.getByTestId("intl-export-TITLE").filter({ visible: true })).toHaveText(["記憶を呼び起こす瀧", "記憶を呼び起こす瀧"]);
  await expect(preview.getByTestId("intl-export-TITLE_INTL").filter({ visible: true })).toHaveText(["Omitted", "Omitted"]);
  await row.getByTestId("intl-check").check();
  await expect(flacRow.getByTestId("intl-export-TITLE")).toHaveText("Memories Awakened");
  await row.getByTestId("intl-result").clear();
  await expect(preview.getByTestId("intl-export-TITLE").filter({ visible: true })).toHaveText(["記憶を呼び起こす瀧", "記憶を呼び起こす瀧"]);

  await api.json("put", profileUrl, { ...profile, flac, mp3: { ...mp3, enabled: false } });
  await page.reload();
  const internationalOnly = await openExportPreview(row);
  await expect(internationalOnly.getByTestId("intl-export-destination").filter({ visible: true })).toHaveCount(1);
  await expect(destination(internationalOnly, "flac").getByTestId("intl-export-TITLE")).toHaveText("Evoking Memories");
  await expect(destination(internationalOnly, "mp3")).toBeHidden();
  await internationalOnly.getByText("Formats off by default").click();
  await expect(destination(internationalOnly, "mp3").getByTestId("intl-export-TITLE")).toBeVisible();
  await expect(destination(internationalOnly, "mp3").getByTestId("intl-export-TITLE")).toHaveText("記憶を呼び起こす瀧 (Evoking Memories)");
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album.id}/tracks`);
  expect(tracks.find((track) => track.id === ids[0])?.tags.TITLE_INTL).toBeUndefined();
});

test("a low-confidence release offers explicit choices during export and saves only after it finishes", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/Bandcamp/Glass Harbor - Tidal Maps");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${album!.id}/tracks`);
  const ids = tracks.map((track) => track.id);
  const originalAlbum = "導き、捧げて e.p";
  const titles = ["導き、捧げて", "人だった", "栄えた都市", "惑星かぞえて"];
  const savedTitles = ["Guide and Devote", "Ex Human", "A Flourished City", "Counting Planets"];
  const suggestedTitles = ["A Parallel Universe", "Pure Circle", "Euclid", "A Parallel Definition"];
  await api.json("post", "/api/tracks/edit", {
    items: ids.map((track_id, index) => ({ track_id, ops: [
      { op: "set", key: "ALBUM", values: [originalAlbum] },
      { op: "set", key: "ALBUM_INTL", values: ["Guide and Devote EP"] },
      { op: "set", key: "ARTIST", values: ["Jyocho"] },
      { op: "set", key: "ALBUMARTIST", values: ["Jyocho"] },
      { op: "set", key: "DATE", values: ["2024"] },
      { op: "set", key: "TITLE", values: [titles[index]] },
      { op: "set", key: "TITLE_INTL", values: [savedTitles[index]] },
    ] })),
  });
  const [profile] = await api.json<[ExportProfile]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile.id}`, {
    ...profile,
    flac: { ...profile.flac, intl_titles: "intl_both" },
    mp3: { ...profile.mp3, intl_titles: "compose" },
  });
  const first = { ...relBase, id: "itunes:101", source: "itunes", title: "A Parallel Universe - EP", artist: "Jyocho", tracks: ids.length,
    confidence: "low", date: "2018-12-05", date_matches: false, store: "US", provides: provides(true, false, 4, 4), detail: msg("iTunes") };
  const second = { ...first, id: "itunes:102", title: "Guide and Devote EP", confidence: "full", date: "2024-12-18", date_matches: true };
  const seen = { gets: [] as string[], posts: [] as unknown[] };
  await mockLookup(page, (release: string | null) => {
    const picked = release === second.id;
    const field = (tag: string, trackIds: number[], original: string, suggestion: string, existing: string) => ({
      ...fld(tag, trackIds, original, [cand(picked ? existing : suggestion, "itunes", "official", { confidence: picked ? "full" : "low", release: picked ? second.id : first.id })], picked ? 0 : null),
      existing,
    });
    return {
      release_candidates: [first, second], chosen: picked ? second.id : first.id,
      fields: [fld("ARTIST", ids, "Jyocho", [], null), fld("ALBUMARTIST", ids, "Jyocho", [], null),
        field("ALBUM", ids, originalAlbum, first.title, second.title),
        ...titles.map((title, index) => field("TITLE", [ids[index]!], title, suggestedTitles[index]!, savedTitles[index]!))],
      errors: [], sources: { discogs: "ok", itunes: "ok" },
    };
  }, seen);
  let exporting = true;
  const run: ExportRun = {
    id: 1, status: "running", can_retry_failed: false, error: null, profile_name: profile.name, destinations: ["flac", "mp3"], policy: "skip",
    created_at: "2026-01-01T10:00:00Z", finished_at: null, cleanup: null, replaygain: null,
    totals: { total: 4, done: 0, pending: 3, running: 1, written: 0, verified: 0, verify_failed: 0, skipped: 0, error: 0, cancelled: 0 },
    by_destination: {}, albums: [], current: [], eta_seconds: null,
  };
  await page.route("**/api/export/runs", (route) => route.fulfill({ json: exporting ? [run] : [] }));
  await page.route(`**/api/export/runs/${run.id}`, (route) => route.fulfill({ json: run }));
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1280, height: 929 });
  const panel = await openReviewFromNote(page, album!.id, true);
  const row = panel.locator('[data-testid="intl-row"][data-current="導き、捧げて"]');
  const apply = panel.getByTestId("intl-apply");
  await expect(panel.getByTestId("intl-release")).toContainText("Release date differs");
  await expect(panel.getByTestId("intl-release")).toContainText("Track count matches");
  await expect(row.getByTestId("intl-status")).toHaveText("Saved");
  await expect(row.getByTestId("intl-result")).toHaveValue("Guide and Devote");
  await expect(row.getByTestId("intl-check")).not.toBeChecked();
  await expect(row.getByTestId("intl-use")).toHaveText("Use →");
  await expect(row.getByTestId("intl-chip")).toHaveCount(0);
  await expect(row.getByTitle("iTunes · store title")).toBeVisible();
  await row.getByTestId("intl-use").press("Enter");
  await expect(row.getByTestId("intl-result")).toHaveValue("A Parallel Universe");
  await expect(row.getByTestId("intl-status")).toHaveText("Review");
  await expect(row.getByTestId("intl-check")).toBeChecked();
  await expect(apply).toHaveText("Apply selected (1)");
  await expect(apply).toBeDisabled();
  await expect(panel.getByTestId("intl-keep-original")).toBeDisabled();
  const preview = await openExportPreview(row);
  await expect(destination(preview, "flac").getByTestId("intl-export-TITLE")).toHaveText("A Parallel Universe");
  await expect(destination(preview, "mp3").getByTestId("intl-export-TITLE")).toHaveText("導き、捧げて (A Parallel Universe)");
  await expect(panel.getByTestId("intl-row").last()).toBeInViewport({ ratio: 1 });
  const screenshot = process.env.FLACFLOW_INTL_SCREENSHOT;
  if (screenshot) await page.screenshot({ path: screenshot, animations: "disabled" });
  await panel.getByTestId("intl-clear").click();
  await expect(row.getByTestId("intl-result")).toHaveValue("A Parallel Universe");
  await expect(row.getByTestId("intl-status")).toHaveText("Excluded");
  await expect(destination(preview, "flac").getByTestId("intl-export-TITLE")).toHaveText("Guide and Devote");
  const changeRelease = panel.getByTestId("intl-change-release");
  await expect(changeRelease).toHaveAttribute("aria-expanded", "false");
  await changeRelease.press("Enter");
  await expect(panel.getByTestId("intl-query")).toBeVisible();
  await panel.getByTestId("intl-release-select").selectOption(second.id);
  await expect(panel.getByTestId("intl-release")).toContainText(second.title);
  await expect(row.getByTestId("intl-result")).toHaveValue("A Parallel Universe");
  await panel.getByTestId("intl-query").fill("Jyocho");
  await panel.getByTestId("intl-query").press("Enter");
  await expect.poll(() => seen.gets.some((query) => new URLSearchParams(query).get("q") === "Jyocho" && new URLSearchParams(query).get("release") === "none")).toBe(true);
  expect(seen.posts).toHaveLength(0);
  await row.getByTestId("intl-check").check();
  exporting = false;
  await expect(apply).toBeEnabled();
  await apply.click();
  await expect(panel).toBeHidden();
  expect(seen.posts).toEqual([{ edits: [{ tag: "TITLE", track_ids: [ids[0]], value: "A Parallel Universe", source: "itunes", evidence: { kind: "official", release: "itunes:101" } }] }]);
});

for (const n of [100, 300]) {
  test(`album review retains off-disc changes on ${n} tracks and distinguishes stylistic variants`, async ({page, api}) => {
    const {album, ids} = await japaneseAlbum(api);
    const res = await api.json<{tracks: Trk[]}>("get", `/api/albums/${album.id}/tracks`);
    const tracks = Array.from({length: n}, (_, i) => ({
      ...res.tracks[0], id: 1000+i, disc: 1+Math.floor(i/25),
      tags: { ...res.tracks[0]!.tags, TRACKNUMBER: [String(i%25+1)], DISCNUMBER: [String(1+Math.floor(i/25))],
        TITLE: [i === 0 ? "Sky" : `楽章 ${i+1}`], ARTIST: [`歌手 ${i}`], ALBUMARTIST: ["Various Artists"] },
    }));
    await page.route("**/api/albums/*/tracks*", (route) => route.fulfill({ json: { ...res, tracks } }));
    const seen = { gets: [] as string[], posts: [] as unknown[] };
    await mockLookup(page, { ...canned(ids), review_revision: "large-test", saved_release: null, errors: [],
      fields: tracks.map((track, i) => fld("TITLE", [track.id], track.tags.TITLE[0]!,
        [cand(i === 0 ? "SKY" : `Part ${i+1}`, "itunes", "official", {market:"US", style_only: i === 0})], 0)) }, seen);
    await page.setViewportSize({width:390,height:844});
    const panel = await openReviewFromNote(page, album.id, true);
    await expect(panel.getByTestId("intl-row")).toHaveCount(n);
    await expect(panel.getByTestId("intl-check").first()).not.toBeChecked();
    await expect(panel.getByTestId("intl-chip").first()).toContainText("US · Solo stile");
    await panel.getByTestId("intl-clear").click();
    await panel.getByTestId("intl-result").first().fill("My sky");
    await panel.getByTestId("intl-disc").selectOption("2");
    await expect(panel.getByTestId("intl-row")).toHaveCount(25);
    await expect(panel.getByTestId("review-apply")).toContainText("Verifica selezione (1)");
    await panel.getByTestId("intl-disc").selectOption("1");
    await expect(panel.getByTestId("intl-result").first()).toHaveValue("My sky");
    expect(seen.gets).toHaveLength(1);
    expect(seen.posts).toHaveLength(0);
  });
}
