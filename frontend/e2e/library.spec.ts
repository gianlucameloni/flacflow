import { checkMobileThemes } from "./mobileThemes";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test.use({ locale: "en-US" });

test("index, search and play without a workspace, then match a new purchase and forget the index", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Qobuz/Yuki/Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const original = fs.readdirSync(copy);
  try {
    await page.goto("/#/");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByTestId("library-add").click();
    const picker = page.getByTestId("folder-picker");
    await picker.getByRole("button", { name: state.exportFlac, exact: true }).click();
    await picker.getByRole("button", { name: "Choose this folder" }).click();
    const card = page.getByTestId("library-album");
    await expect(card).toContainText("Night Signals");
    await page.getByRole("button", { name: "Check indexed files" }).click();
    await expect(page.getByRole("dialog")).toContainText("Files checked · 6");
    await page.keyboard.press("Escape");
    const scale = page.getByRole("slider", { name: "Cover size" });
    await scale.press("ArrowRight");
    await expect(scale).toHaveValue("190");
    await card.hover();
    await page.locator(".library-play").click();
    await expect(page.getByTestId("player-bar")).toContainText("Night Signals");
    await page.getByTestId("player-close").click();
    await page.reload();
    await expect(scale).toHaveValue("190");
    await expect(card).toHaveCount(1);
    const search = page.getByTestId("library-search");
    await search.fill("Not an artist");
    await expect(page.getByText(/No matches\./)).toBeVisible();
    await search.fill("yuki");
    await card.click();
    const dialog = page.getByTestId("library-detail");
    await expect(dialog.getByRole("listitem")).toHaveCount(6);
    const group = "6e335887-60ba-38f0-95af-fae7774336bf";
    let lookups = 0;
    await page.route("**/api/library/albums/*/similar?*", route => {
      lookups++;
      return route.fulfill({ json: { matched: true, partial: false, lastfm: null, items: [
        { local: [], id: group, sources: ["listenbrainz", "lastfm"], artist: "Radiohead", album: "In Rainbows", detail: "", basis: "tracks" }] } });
    });
    await page.route("**/api/library/similar/album/*/links?*", route =>
      route.fulfill({ json: { qobuz: "https://www.qobuz.com/us-en/album/in-rainbows/1" } }));
    await expect(dialog.locator(".record-row").getByText("Discover similar music")).toHaveCount(0);
    await expect(dialog.getByText("Match", { exact: true })).toHaveCount(0);
    await expect(dialog.getByRole("button", { name: "Play matching tracks" })).toHaveCount(0);
    await expect(dialog.getByRole("checkbox", { name: /Show only matching/ })).toHaveCount(0);
    await dialog.getByTestId("record-similar").click();
    const suggestions = dialog.getByTestId("similar-albums");
    expect(lookups).toBe(0);
    await suggestions.getByRole("button", { name: "Find similar albums" }).click();
    await expect(suggestions.getByRole("link", { name: "Open Radiohead · In Rainbows on Qobuz" }))
      .toHaveAttribute("href", "https://www.qobuz.com/us-en/album/in-rainbows/1");
    await dialog.getByTestId("record-tracks").click();
    await dialog.getByTestId("record-similar").click();
    await suggestions.getByRole("combobox").selectOption("tidal");
    await expect(suggestions.getByRole("link", { name: "Search for Radiohead · In Rainbows on Tidal" }))
      .toHaveAttribute("href", "https://tidal.com/search/albums?q=Radiohead%20In%20Rainbows");
    await expect(suggestions.getByText(/ListenBrainz.*Last.fm/)).toBeVisible();
    expect(lookups).toBe(1);
    const saved = page.waitForEvent("download");
    await suggestions.getByRole("button", { name: "Export CSV" }).click();
    const csv = fs.readFileSync(await (await saved).path(), "utf8");
    expect(csv).toContain(`1,album,Radiohead,In Rainbows,ListenBrainz + Last.fm,tracks,`);
    expect(csv).toContain("https://www.qobuz.com/us-en/album/in-rainbows/1,direct");
    await dialog.getByRole("button", { name: "Play album" }).click();
    await dialog.getByTestId("library-back").click();
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Pause");
    await page.getByTestId("player-close").click();
    await api.openWorkspace(purchase);
    await api.applyPipeline();
    await page.goto("/#/");
    const notice = page.getByTestId("library-notice");
    await notice.locator("summary").click();
    await expect(notice).toContainText("Same audio MD5s");
    const related = page.getByRole("checkbox", { name: /Only albums with library matches/ });
    await related.check();
    await expect(related).toBeChecked();
    await related.uncheck();
    await notice.getByRole("button", { name: "Compare purchase" }).first().click();
    const comparison = page.getByRole("dialog", { name: "Compare purchase" });
    await expect(comparison).toContainText("FLAC header match");
    const release = comparison.getByTestId("publication-details");
    await release.locator("summary").click();
    await expect(release.getByText("DATE", { exact: true })).toBeVisible();
    await comparison.getByLabel("New folder suffix").fill("Second edition");
    await comparison.getByRole("button", { name: "Preview paths" }).click();
    await expect(comparison.getByRole("listitem").first()).toContainText("Second edition");
    await comparison.getByRole("button", { name: "Save pairing" }).click();
    await expect(notice).toContainText("Pairing saved");
    await notice.getByRole("button", { name: /Qobuz/ }).click();
    await expect(dialog).toContainText(copy);
    await page.keyboard.press("Escape");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByTestId("library-roots").locator("summary").click();
    await page.getByRole("button", { name: "Remove from index" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Remove from index" }).click();
    await expect(card).toHaveCount(0);
    expect(fs.readdirSync(copy)).toEqual(original);
    await expect.poll(() => api.json("get", "/api/library/folders")).toEqual([]);
  } finally {
    for (const root of await api.json<{ id: number; path: string }[]>("get", "/api/library/folders")) {
      if (root.path === state.exportFlac) await api.json("delete", `/api/library/folders/${root.id}`);
    }
  }
});

test("search matching tracks, change album playback scope, and restore a saved track view", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Library exploration/Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: copy });
  try {
    await page.goto("/#/library");
    const search = page.getByTestId("library-search");
    await search.fill("Opening");
    const card = page.getByTestId("library-album");
    await expect(card).toContainText("1 of 6 tracks match");
    await card.click();
    const dialog = page.getByTestId("library-detail");
    await expect(dialog.getByRole("listitem")).toHaveCount(6);
    await dialog.getByRole("checkbox", { name: "Show only matching tracks" }).check();
    await expect(dialog.getByRole("listitem")).toHaveCount(1);
    await dialog.getByRole("button", { name: "Play album", exact: true }).click();
    await dialog.getByTestId("library-back").click();
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await expect(page.getByTestId("player-next")).toBeEnabled();
    await card.click();
    await dialog.getByRole("button", { name: "Play matching tracks" }).click();
    await dialog.getByTestId("library-back").click();
    await expect(page.getByTestId("player-next")).toBeDisabled();

    await page.getByRole("button", { name: "Album table" }).click();
    await expect(page.getByRole("table").getByRole("button", { name: "Night Signals" })).toBeVisible();
    await page.getByRole("button", { name: "Tracks", exact: true }).click();
    const tracks = page.getByTestId("library-track");
    await expect(tracks).toHaveCount(1);
    await page.getByText("Columns", { exact: true }).click();
    await page.getByRole("checkbox", { name: "File path" }).check();
    await page.getByRole("button", { name: "Save view", exact: true }).click();
    await page.getByRole("textbox", { name: "View name" }).fill("Openings");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await search.clear();
    await expect(tracks).toHaveCount(6);
    await page.getByRole("button", { name: "Smart playlists" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Play", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await expect(page.getByTestId("player-next")).toBeDisabled();
    await page.getByRole("combobox", { name: "Saved views" }).selectOption("Openings");
    await expect(tracks).toHaveCount(1);
    await page.reload();
    await expect(search).toHaveValue("Opening");
    await expect(page.getByRole("columnheader", { name: "File path" })).toBeVisible();
    await tracks.getByRole("checkbox", { name: "Select Opening" }).check();
    await expect(page.getByRole("button", { name: "Play selection" })).toBeEnabled();
  } finally {
    await api.json("delete", `/api/library/folders/${result.folder_id}`);
  }
});

test("browse guest artists, real tag values, and folders with the current filters", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const root = path.join(state.exportFlac, "Exploration");
  const copy = path.join(root, "Artist", "Night Signals");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const first = path.join(copy, "1_01_Opening.flac");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c", [
    "import sys",
    "from mutagen.flac import FLAC",
    "track = FLAC(sys.argv[1])",
    "track['ARTISTS'] = ['Yuki Tanaka', 'Guest, Inc.']",
    "track['ALBUMARTIST'] = ['Night Ensemble']",
    "track['GENRE'] = ['Jazz, Rock', 'Classical']",
    "track['COMPOSER'] = ['Bach, J. S.']",
    "track['WORK'] = ['Partita: I']",
    "track['PERFORMER'] = ['Quartet, Inc.', 'Soloist']",
    "track.save()",
  ].join("\n"), first], { cwd: path.resolve(import.meta.dirname, "../..") });
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
  try {
    await page.goto("/#/library");
    const filters = page.getByTestId("library-filters");
    await filters.locator("summary").first().click();
    await filters.getByText("Genre", { exact: true }).click();
    await filters.getByRole("checkbox", { name: /Jazz, Rock/ }).check();

    await page.getByRole("button", { name: "Artists", exact: true }).click();
    const albumArtist = page.getByRole("button", { name: "Album artist", exact: true });
    await expect(albumArtist).toHaveAttribute("aria-pressed", "true");
    await page.getByRole("button", { name: /^Night Ensemble/ }).click();
    await expect(page.getByTestId("library-album")).toContainText("1 of 6 tracks match");
    await expect(page.getByRole("button", { name: /Album artist: Night Ensemble/ })).toBeVisible();
    await page.goBack();
    await expect(albumArtist).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: /^Yuki Tanaka/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Main artists", exact: true }).click();
    await page.getByRole("button", { name: /^Yuki Tanaka/ }).waitFor();
    await expect(page.getByRole("button", { name: /^Guest, Inc\./ })).toHaveCount(0);
    await page.getByRole("button", { name: "Guest artists" }).click();
    await page.getByRole("button", { name: /^Guest, Inc\./ }).click();
    await expect(page.getByTestId("library-album")).toContainText("1 of 6 tracks match");

    await page.getByRole("button", { name: "Tags", exact: true }).click();
    await page.getByRole("button", { name: /^Jazz, Rock/ }).waitFor();
    await expect(page.getByRole("button", { name: /^Rock\b/ })).toHaveCount(0);
    await page.getByTestId("library-tag-path").locator("summary").click();
    await page.getByRole("button", { name: "Composer › Work › Performer" }).click();
    await page.getByRole("button", { name: /^Bach, J\. S\./ }).click();
    await page.getByRole("button", { name: /^Partita: I/ }).click();
    await page.getByRole("button", { name: /^Quartet, Inc\./ }).click();
    await page.getByRole("button", { name: "Show tracks" }).click();
    await expect(page.getByTestId("library-track")).toHaveCount(1);

    await page.getByRole("button", { name: "Folders", exact: true }).click();
    await page.getByRole("button", { name: new RegExp(`^${root}`) }).click();
    await page.getByRole("button", { name: /^Artist\b/ }).click();
    await page.getByRole("button", { name: /^Night Signals/ }).click();
    await page.getByRole("button", { name: "Show tracks" }).click();
    await expect(page.getByTestId("library-track")).toContainText("Opening");
    await expect(filters.getByRole("checkbox", { name: /Jazz, Rock/ })).toBeChecked();
  } finally {
    await api.json("delete", `/api/library/folders/${result.folder_id}`);
  }
});

test("add one missing purchase track without replacing the other five", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Incomplete");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const files = fs.readdirSync(copy, { recursive: true }).map(String).filter(name => name.endsWith(".flac"));
  const absent = files.at(-1)!;
  fs.unlinkSync(path.join(copy, absent));
  const first = fs.readFileSync(path.join(copy, files[0]!));
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: copy });
  try {
    await api.openWorkspace(purchase);
    await page.goto("/#/");
    const notice = page.getByTestId("library-notice");
    await notice.locator("summary").click();
    await notice.getByRole("button", { name: "Compare purchase" }).first().click();
    const dialog = page.getByRole("dialog", { name: "Compare purchase" });
    await dialog.getByRole("button", { name: "Preview additions" }).click();
    await dialog.getByRole("checkbox", { name: path.basename(absent) }).check();
    await dialog.getByRole("checkbox", { name: "I confirm this is the same edition" }).check();
    await dialog.getByRole("button", { name: "Add selected files" }).click();
    await expect(dialog).toHaveCount(0);
    expect(fs.existsSync(path.join(copy, path.basename(absent)))).toBe(true);
    expect(fs.readFileSync(path.join(copy, files[0]!)).equals(first)).toBe(true);
  } finally {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status)
      .not.toBe("running");
    await api.json("delete", `/api/library/folders/${result.folder_id}`);
  }
});

test("replace tags on a single paired track and restore its original bytes", async ({ api, page, state }) => {
  const purchase = "Acquisti/2026-12 OTOTOY/Night Signals";
  const copy = path.join(state.exportFlac, "Previous");
  fs.cpSync(path.join(state.source, purchase), copy, { recursive: true });
  const files = fs.readdirSync(copy, { recursive: true }).map(String).filter(name => name.endsWith(".flac"));
  const originals = files.map(name => fs.readFileSync(path.join(copy, name)));
  const changed = () => files.filter((name, i) => !fs.readFileSync(path.join(copy, name)).equals(originals[i]!));
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: copy });
  const idle = () => expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status)
    .not.toBe("running");
  try {
    await api.openWorkspace(purchase);
    const [album] = await api.albums();
    const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
    await api.json("patch", "/api/tracks/tags", {
      track_ids: tracks.map(track => track.id), ops: [{ op: "set", key: "GENRE", values: ["Edited"] }],
    });
    await idle();
    await page.goto("/#/");
    const notice = page.getByTestId("library-notice");
    await notice.locator("summary").click();
    await notice.getByRole("button", { name: "Compare purchase" }).first().click();
    const dialog = page.getByRole("dialog", { name: "Compare purchase" });
    await dialog.getByText("Controlled replacement").click();
    await dialog.getByRole("checkbox", { name: "Workspace tags" }).check();
    await dialog.getByText(/Personal fields to keep/).click();
    await dialog.getByRole("checkbox", { name: "TITLE", exact: true }).check();
    await dialog.getByRole("button", { name: "Preview replacement" }).click();
    await expect(dialog.getByText(/Recovery copy .*30 days/)).toBeVisible();
    await dialog.getByRole("checkbox", { name: /\.flac.*GENRE/ }).first().check();
    const replace = dialog.getByRole("button", { name: "Replace selected files" });
    await expect(replace).toBeDisabled();
    await dialog.getByRole("checkbox", { name: /I confirm the same edition/ }).check();
    await replace.click();
    await expect(dialog).toHaveCount(0);
    expect(changed()).toHaveLength(1);
    await idle();
    await page.goto("/#/tools/history");
    await page.getByTestId("library-activity").getByRole("button", { name: "Preview restore" }).first().click();
    await page.getByRole("button", { name: "Confirm restore" }).click();
    await expect.poll(changed).toEqual([]);
  } finally {
    // The restore starts its own scan, which may begin after the first check.
    await expect(async () => {
      await idle();
      await api.json("delete", `/api/library/folders/${result.folder_id}`);
    }).toPass({ timeout: 15_000 });
  }
});

test("album cards show the year once and retain edition details and formats", async ({ api, page, state }) => {
  const copy = path.join(state.exportFlac, "Card dates");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), copy, { recursive: true });
  const scan = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: copy });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.route("**/api/library/albums?*", async route => {
      const response = await route.fetch();
      const { items: [album] } = await response.json();
      const base = { ...album, year: "2004", formats: ["MP3"], variants: [], provider: null };
      const items = [
        { ...base, edition: "2004" },
        { ...base, id: 102, edition: "2004-09-14 · Merge Records · MRG255", provider: "Qobuz",
          variants: [{ id: 102, codec: "FLAC" }, { id: 103, codec: "MP3" }] },
        { ...base, id: 104, year: null, edition: null },
      ];
      await route.fulfill({ json: { items, total: items.length } });
    });
    await page.goto("/#/library");
    const cards = page.getByTestId("library-album");
    await expect(cards).toHaveCount(3);
    const lines = (index: number) => cards.nth(index).locator(":scope > span").allTextContents();
    expect((await lines(0)).slice(2, -1)).toEqual(["2004 · MP3"]);
    expect((await lines(1)).slice(2, -1)).toEqual(["Merge Records · MRG255 · Qobuz", "2004 · FLAC / MP3"]);
    expect((await lines(2)).slice(2, -1)).toEqual(["MP3"]);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("switch editions without mixing bonus tracks", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Editions");
  const source = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c", [
    "import sys, shutil, pathlib",
    "from mutagen.flac import FLAC",
    "for album in ('Spectrum', 'Spectrum (Expanded Edition)'):",
    "    folder = pathlib.Path(sys.argv[2]) / album",
    "    folder.mkdir(parents=True)",
    "    for number, title in enumerate(['Opening', 'Encore'] if '(' in album else ['Opening'], 1):",
    "        track = FLAC(shutil.copyfile(sys.argv[1], folder / (title + '.flac')))",
    "        track['ALBUM'] = album",
    "        track['TITLE'] = title",
    "        track['TRACKNUMBER'] = str(number)",
    "        track.save()",
  ].join("\n"), source, root], { cwd: path.resolve(import.meta.dirname, "../..") });
  const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const cards = page.getByTestId("library-album");
    await expect(cards).toHaveCount(2);
    await cards.filter({ hasText: "Expanded Edition" }).click();
    const editions = page.getByTestId("library-editions");
    await editions.getByRole("button", { name: "Review", exact: true }).click();
    await editions.getByRole("button", { name: "Compare track lists" }).click();
    await expect(page.getByTestId("track-comparison")).toContainText("Encore");
    await page.keyboard.press("Escape");
    await editions.getByRole("button", { name: "Add as another edition" }).click();
    await editions.getByRole("button", { name: "Prefer for my profile" }).click();
    await expect(editions.getByRole("button", { name: "Clear preference" })).toBeVisible();
    await expect(page.getByTestId("library-detail")).toContainText("Encore");
    const selector = editions.getByRole("combobox");
    const other = await selector.locator("option:not(:checked)").getAttribute("value");
    await selector.selectOption(other!);
    await expect(page.getByRole("heading", { name: "Spectrum", exact: true })).toBeVisible();
    await expect(page.getByTestId("library-detail")).not.toContainText("Encore");
    await page.getByTestId("library-back").click();
    await page.getByRole("checkbox", { name: "Group editions" }).check();
    await expect(cards).toHaveCount(1);
    await expect(cards).toContainText("Expanded Edition");
  } finally {
    await api.json("delete", `/api/library/folders/${result.folder_id}`);
  }
});

test.describe("mastering selector", () => {
  test.use({ hasTouch: true });
  test("mastering switches the exact copy and leaves unknown mastering unspecified", async ({ api, page, state }) => {
    const root = path.join(state.exportFlac, "Masters");
    const source = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
    execFileSync("uv", ["run", "--project", "backend", "python", "-c", [
      "import sys, shutil, pathlib",
      "from mutagen.flac import FLAC",
      "for label in ['First', 'Second']:",
      "    folder = pathlib.Path(sys.argv[2]) / label",
      "    folder.mkdir(parents=True)",
      "    track = FLAC(shutil.copyfile(sys.argv[1], folder / '01.flac'))",
      "    track['ALBUM'] = 'Spectrum'",
      "    track['TITLE'] = label",
      "    if label == 'Second': track['MASTERING'] = '2024 Remaster'",
      "    track.save()",
    ].join("\n"), source, root], { cwd: path.resolve(import.meta.dirname, "../..") });
    const result = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
    try {
      await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
      await page.goto("/#/library");
      const cards = page.getByTestId("library-album");
      await expect(cards).toHaveCount(2);
      await cards.first().click();
      const section = page.getByTestId("library-editions");
      await section.getByRole("button", { name: "Review", exact: true }).tap();
      await section.getByRole("button", { name: "Same edition, different copy" }).tap();
      const master = section.getByRole("combobox", { name: /Mastering/ });
      await expect(master).toContainText("Mastering unspecified");
      await checkMobileThemes(page, async () => {
        await master.focus();
        await expect(master).toBeFocused();
      });
      await master.selectOption("2024 Remaster");
      await expect(master).toHaveValue("2024 Remaster");
      await expect(page.getByTestId("library-detail").getByText("Second", { exact: true }).first()).toBeVisible();
      await master.selectOption("");
      await expect(master).toHaveValue("");
      await expect(page.getByTestId("library-detail").getByText("First", { exact: true }).first()).toBeVisible();
    } finally {
      await api.json("delete", `/api/library/folders/${result.folder_id}`);
    }
  });
});
