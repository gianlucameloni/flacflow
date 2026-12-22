import type { Page } from "@playwright/test";
import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

async function checkModeCards(page: Page) {
  const viewport = page.viewportSize()!;
  const cards = page.getByTestId("norm-mode-picker").getByRole("radio");
  await expect(cards).toHaveCount(3);
  for (const width of [1440, 1024, 650, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const boxes = await cards.evaluateAll(nodes => nodes.map(card => {
      const title = card.querySelector("strong")!;
      const box = title.getBoundingClientRect();
      const warning = card.querySelector(".norm-mode-warning");
      const example = warning?.previousElementSibling;
      const overlap = warning && example && warning.getBoundingClientRect().top < example.getBoundingClientRect().bottom;
      return { overlap, top: box.top, lines: box.height / parseFloat(getComputedStyle(title).lineHeight),
        overflow: card.scrollWidth > card.clientWidth };
    }));
    expect(boxes.every(box => box.lines === 1 && !box.overflow && !box.overlap)).toBe(true);
    expect(new Set(boxes.map(box => box.top)).size).toBe(width >= 1024 ? 1 : 3);
  }
  await page.setViewportSize(viewport);
}

test("Latin edition spellings stay in monolingual mode, hold warnings, and support section undo", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{tracks:{id:number;tags:Record<string,string[]>}[]}>("get",url+"/tracks")).tracks;
  const titles = ["tree,stone", "RiverSong", "AM2:00", "Midnight Walk", "Quiet Dawn", "Last Light"];
  const spellings = ["Tree, Stone", "River Song", "AM 2:00"];
  await api.json("post", "/api/tracks/edit", {items: (await read()).map((track, i) => ({
    track_id: track.id, ops: [
      {op:"set", key:"ALBUM", values:["Evening Walk"]},
      {op:"set", key:"ARTIST", values:["Yuki Tanaka"]},
      {op:"set", key:"ALBUMARTIST", values:["Yuki Tanaka"]},
      {op:"set", key:"TITLE", values:[titles[i]!]},
    ],
  }))});
  const before = await read();
  await page.route("**/online-fill?**", async route => {
    try {
      const response = await route.fetch();
      const data = await response.json();
      if (new URL(route.request().url()).searchParams.has("selected_only")) {
        data.differs = before.slice(0, 3).map((track, i) => ({
          tag: "TITLE", current: track.tags.TITLE, track_ids: [track.id], severity: "info",
          source: "musicbrainz", release: data.chosen, value: spellings[i], ticked: true, name_class: "style",
        }));
        data.differs.push({ ...data.differs[0], track_ids: [before[3]!.id], current: before[3]!.tags.TITLE,
          name_class: "warning", alignment: "duration_conflict", value: "Different song", ticked: false });
      }
      await route.fulfill({response, json: data});
    } catch {
      // Ignore in-flight fetches disposed when the test closes the page.
    }
  });
  await page.route("**/intl-titles?**", route => route.fulfill({ json: { chosen: "musicbrainz:ed", fields: [], artist_credits: [], errors: [] } }));
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  const prep = page.getByTestId("norm-edition-preparation");
  await expect(prep.getByText("Edition spellings").locator("..")).toContainText("3");
  await expect(prep.getByText("Tracks with alternate titles").locator("..")).toContainText("4 of 6");
  await expect(prep).toContainText("Single-script album");
  await expect(prep.getByTestId("norm-prep-mode-style")).toHaveAttribute("aria-checked", "true");
  await checkModeCards(page);
  await page.getByTestId("norm-edition-continue").click();

  const dialog = page.getByTestId("normalization");
  const grid = dialog.locator(".norm-ng");
  // Monolingual album: 4-column layout with ZERO mention of international name columns
  await expect(grid).toHaveAttribute("data-mode", "mono");
  await expect(grid).not.toContainText("International variant");
  await expect(grid).not.toContainText("In exported file");

  const styleRows = dialog.locator('[data-testid="name-review"][data-tag="TITLE"]').filter({ hasText: "Style only" });
  await expect(styleRows).toHaveCount(3);
  for (const [index, title] of spellings.entries()) {
    await expect(styleRows.nth(index).locator("input.norm-cell-input")).toHaveValue(title);
  }
  const warningRow = dialog.locator('[data-testid="name-review"][data-tag="TITLE"]').filter({ hasText: "Different song" });
  await expect(warningRow).toContainText("Duration differs");
  await expect(warningRow.locator("input.norm-cell-input")).toHaveValue("Midnight Walk");

  await checkMobileThemes(page, async () => {
    await expect(warningRow).toHaveCSS("outline-style", "solid");
    const contrast = await dialog.locator(".norm-nav").evaluate(nav => {
      const ctx = document.createElement("canvas").getContext("2d")!;
      function luminance(color: string) {
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, 1, 1);
        const channels = Array.from(ctx.getImageData(0, 0, 1, 1).data, n => n / 255)
          .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
        return 0.2126 * channels[0]! + 0.7152 * channels[1]! + 0.0722 * channels[2]!;
      }
      const bg = luminance(getComputedStyle(nav).backgroundColor);
      const fg = luminance(getComputedStyle(nav.querySelector("nav button")!).color);
      return (Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05);
    });
    expect(contrast).toBeGreaterThanOrEqual(4.5);
  });

  // Explicit opt-in decision on warning row + undo
  await warningRow.getByRole("button", { name: "Use edition" }).click();
  await expect(warningRow.locator("input.norm-cell-input")).toHaveValue("Different song");
  await expect(warningRow).toContainText("Edition confirmed");
  await expect(warningRow).toHaveCSS("outline-style", "none");

  // Opt-in toggle reveals _INTL columns cleanly on demand, and hides them again
  await page.getByTestId("norm-enable-intl").click();
  await expect(grid).toHaveAttribute("data-mode", "intl");
  await expect(grid).toContainText("International variant");
  await page.getByTestId("norm-disable-intl").click();
  await expect(grid).toHaveAttribute("data-mode", "mono");

  // Filter to changed rows and test section undo + Data & cover draft persistence
  await page.getByTestId("norm-filter-changed").click();
  await expect(dialog.locator('[data-testid="name-review"][data-tag="TITLE"]')).toHaveCount(4);
  await page.getByTestId("norm-filter-all").click();

  const undo = page.getByTestId("norm-section-undo");
  const clear = page.getByTestId("norm-section-clear");
  await page.getByTestId("norm-next").click();
  const label = dialog.getByRole("row").filter({hasText: "LABEL"}).first().locator("input.input");
  await label.fill("Independent Label");
  await clear.click();
  await expect(label).toHaveValue("Aurora Records");
  await undo.click();
  await expect(label).toHaveValue("Independent Label");

  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", {name: "Close", exact: true}).click();
  await page.getByTestId("normalize-album").click();
  await expect(label).toHaveValue("Independent Label");
  expect((await read()).map(t => [t.id, t.tags])).toEqual(before.map(t => [t.id, t.tags]));
});

test("reverse internationalization pairs Latin purchase with Japanese edition atomically in one click", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{tracks:{id:number;tags:Record<string,string[]>}[]}>("get", url + "/tracks")).tracks;
  const latinTitles = ["End Roll", "Whisper", "Starlight", "Winter Rain", "Paper Moon", "Frozen Flower"];
  const jpTitles = ["エンドロール", "囁き", "スターライト", "冬の雨", "ペーパームーン", "六花"];
  await api.json("post", "/api/tracks/edit", { items: (await read()).map((track, i) => ({
    track_id: track.id,
    ops: [
      { op: "set", key: "ALBUMARTIST", values: ["Rokudenashi"] },
      { op: "set", key: "ARTIST", values: ["Rokudenashi"] },
      { op: "set", key: "ALBUM", values: ["Frozen Flower"] },
      { op: "set", key: "TITLE", values: [latinTitles[i]!] },
    ],
  })) });
  const before = await read();

  await page.route("**/online-fill?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    if (new URL(route.request().url()).searchParams.has("selected_only")) {
      data.differs = [
        { tag: "ALBUMARTIST", current: ["Rokudenashi"], track_ids: before.map(t => t.id), severity: "info",
          source: "musicbrainz", release: data.chosen, value: "ロクデナシ", ticked: false, name_class: "review" },
        ...before.map(t => ({
          tag: "ARTIST", current: ["Rokudenashi"], track_ids: [t.id], severity: "info",
          source: "musicbrainz", release: data.chosen, value: "ロクデナシ", ticked: false, name_class: "review",
        })),
        { tag: "ALBUM", current: ["Frozen Flower"], track_ids: before.map(t => t.id), severity: "info",
          source: "musicbrainz", release: data.chosen, value: "六花", ticked: false, name_class: "review" },
        ...before.map((t, i) => ({
          tag: "TITLE", current: [latinTitles[i]!], track_ids: [t.id], severity: "info",
          source: "musicbrainz", release: data.chosen, value: jpTitles[i]!, ticked: false, name_class: "review",
        })),
      ];
    }
    await route.fulfill({ response, json: data });
  });
  await page.route("**/intl-titles?**", route => {
    const release = new URL(route.request().url()).searchParams.get("release");
    return route.fulfill({ json: { chosen: release, fields: [], artist_credits: [], errors: [] } });
  });

  // Configure FLAC profile to export international as primary + keep *_ORIGINAL (Rokudenashi user setup)
  const [profile] = await api.json<{ id: number; flac: Record<string, unknown> }[]>("get", "/api/export-profiles");
  const profileUrl = `/api/export-profiles/${profile!.id}`;
  try {
    await api.json("put", profileUrl, {
      ...profile,
      flac: { ...profile!.flac, enabled: true, intl_titles: "intl_keep" },
    });

    await page.goto("/#/album/" + album!.id + "?review=normalize");
    await page.getByTestId("norm-include-rules").uncheck();
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-lookup").click();
    await page.getByTestId("norm-candidate").first().click();
    await page.getByTestId("norm-next").click();

    const prep = page.getByTestId("norm-edition-preparation");
    await expect(prep).toContainText("Internationalization active");
    await expect(prep.getByTestId("norm-prep-mode-pair")).toHaveAttribute("aria-checked", "true");
    const warning = prep.getByTestId("norm-prep-mode-adopt").locator(".norm-mode-warning");
    await expect(warning).toBeVisible();
    await checkModeCards(page);
    await warning.evaluate(el => { el.textContent += "ビリケン - Biriken ".repeat(12); });
    await checkModeCards(page);
    await expect(prep).toContainText("In exported file");
    await page.getByTestId("norm-edition-continue").click();

    const dialog = page.getByTestId("normalization");
    const grid = dialog.locator(".norm-ng");
    await expect(grid).toHaveAttribute("data-mode", "intl");

    // Artist, Album, and all 6 Tracks are paired automatically with zero manual copy-paste!
    const artistRow = dialog.getByTestId("album-credit").first();
    await expect(artistRow.locator("input.norm-cell-input").first()).toHaveValue("ロクデナシ");
    await expect(artistRow.locator("input.norm-cell-input").last()).toHaveValue("Rokudenashi");
    await expect(artistRow.locator(".norm-ng-export")).toContainText("Rokudenashi");
    await expect(artistRow.locator(".norm-ng-export")).toContainText("ロクデナシ");

    const primaryBox = artistRow.locator(".norm-cell-box").first();
    await expect(primaryBox).toHaveClass(/is-changed/);
    await artistRow.getByTestId("credit-edit").click();
    await page.getByTestId("credit-one").click();
    await expect(artistRow.locator("input.norm-cell-input").first()).toHaveValue("ロクデナシ");
    await expect(artistRow.getByTestId("credit-variant")).toHaveValue("Rokudenashi");
    await expect(primaryBox).toHaveClass(/is-changed/);
    await artistRow.locator("input.norm-cell-input").first().fill("My artist");
    await expect(primaryBox).toHaveClass(/is-manual/);
    await artistRow.getByRole("button", { name: "Reset" }).click();
    await expect(primaryBox).toHaveClass(/is-changed/);

    const albumRow = dialog.locator('[data-testid="name-review"][data-tag="ALBUM"]');
    await expect(albumRow.locator("input.norm-cell-input").first()).toHaveValue("六花");
    await expect(albumRow.locator("input.norm-cell-input").last()).toHaveValue("Frozen Flower");
    await expect(albumRow.locator(".norm-ng-export")).toContainText("Frozen Flower");
    await expect(albumRow.locator(".norm-ng-export")).toContainText("ALBUM_ORIGINAL");

    const track1 = dialog.locator('[data-testid="name-review"][data-tag="TITLE"]').first();
    await expect(track1.locator("input.norm-cell-input").first()).toHaveValue("エンドロール");
    await expect(track1.locator("input.norm-cell-input").last()).toHaveValue("End Roll");
    await expect(track1.locator(".norm-ng-export")).toContainText("End Roll");
    await expect(track1.locator(".norm-ng-export")).toContainText("TITLE_ORIGINAL");

    // Inversion guardrail triggers if swapped under intl_keep and Fix order repairs it in one click
    await page.getByTestId("norm-swap-all").click();
    await expect(page.getByTestId("norm-inversion-alert")).toBeVisible();
    await page.getByTestId("norm-fix-inversion").click();
    await expect(page.getByTestId("norm-inversion-alert")).toHaveCount(0);
    await expect(track1.locator("input.norm-cell-input").first()).toHaveValue("エンドロール");
    await expect(track1.locator("input.norm-cell-input").last()).toHaveValue("End Roll");

    // Verify the compiled preview request carries atomic Japanese edits + Latin intl_edits
    const previewReq = page.waitForRequest(r => r.url().endsWith("/metadata-review/preview") && r.method() === "POST");
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-next").click();
    const payload = (await previewReq).postDataJSON() as {
      edits: { tag: string; value: string }[];
      local_edits: { tag: string; value: string }[];
      intl_edits: { tag: string; value: string }[];
    };
    const primaryWrites = [...payload.edits, ...payload.local_edits];
    expect(primaryWrites.some(e => e.tag === "ALBUMARTIST" && e.value === "ロクデナシ")).toBe(true);
    expect(primaryWrites.some(e => e.tag === "ALBUM" && e.value === "六花")).toBe(true);
    expect(primaryWrites.some(e => e.tag === "TITLE" && e.value === "エンドロール")).toBe(true);
    expect(payload.intl_edits.some(e => e.tag === "ALBUMARTIST" && e.value === "Rokudenashi")).toBe(true);
    expect(payload.intl_edits.some(e => e.tag === "ALBUM" && e.value === "Frozen Flower")).toBe(true);
    expect(payload.intl_edits.some(e => e.tag === "TITLE" && e.value === "End Roll")).toBe(true);
  } finally {
    await api.json("put", profileUrl, profile);
  }
});

test("Data and cover respects configured tag schema", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const general = await api.json<{ tag_schema: { required: string[]; recommended: string[]; keep: string[]; album: string[] } }>("get", "/api/settings/general");
  const original = general.tag_schema;
  try {
    await api.json("put", "/api/settings/general", {
      tag_schema: {
        ...original,
        required: original.required.filter(k => k !== "LABEL"),
        recommended: original.recommended.filter(k => k !== "LABEL"),
        album: original.album.filter(k => k !== "LABEL"),
      },
    });
    await page.goto("/#/album/" + album!.id + "?review=normalize");
    const dialog = page.getByTestId("normalization");
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-next").click();
    await expect(page.getByTestId("norm-current-cover")).toBeVisible();
    await expect(dialog.getByRole("row").filter({ hasText: "LABEL" })).toHaveCount(0);
  } finally {
    await api.json("put", "/api/settings/general", { tag_schema: original });
  }
});

test("one shared artist variant, a primary correction and a Latin album variant survive a draft", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id + "/tracks";
  const read = async () => (await api.json<{ tracks: { id: number; tags: Record<string, string[]> }[] }>("get", url)).tracks;
  const artist = "宇宙コンビニ";
  const title = "Dampweed (Live at Place, 1999)";
  await api.json("post", "/api/tracks/edit", { items: (await read()).map((track, i) => ({
    track_id: track.id, ops: [
      ...["ARTIST", "ALBUMARTIST"].map(key => ({ op: "set", key, values: [artist] })),
      { op: "set", key: "ALBUM", values: ["Moon"] },
      { op: "set", key: "TITLE", values: [i ? "Other " + i : "Dampweed (Live, 1999)"] },
    ],
  })) });
  const before = await read();
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  await expect(page.getByTestId("album-credit")).toHaveCount(1);
  await page.getByTestId("credit-variant").fill("Uchu Conbini");
  const albumName = page.locator('[data-testid="name-review"][data-tag="ALBUM"]');
  await albumName.locator("input.norm-cell-input").last().fill("Luna");
  const first = page.locator('[data-testid="name-review"][data-tag="TITLE"]').first();
  await first.locator("input.norm-cell-input").first().fill(title);
  await page.getByTestId("norm-save").click();
  const dialog = page.getByTestId("normalization");
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await expect(first.locator("input.norm-cell-input").first()).toHaveValue(title);
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  await expect(page.getByTestId("norm-matrix")).toContainText(title);
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-confirm-ok").click();
  await expect.poll(async () => (await read())[0]!.tags.TITLE).toEqual([title]);
  const after = await read();
  for (const { tags } of after) {
    expect(tags).toMatchObject({ ARTIST: [artist], ALBUMARTIST: [artist], ARTIST_INTL: ["Uchu Conbini"],
      ALBUMARTIST_INTL: ["Uchu Conbini"], ALBUM: ["Moon"], ALBUM_INTL: ["Luna"] });
    expect(tags.TITLE_INTL).toBeUndefined();
    expect(tags.TITLE_ORIGINAL).toBeUndefined();
  }
  await dialog.getByRole("button", { name: "Undo changes" }).click();
  await expect.poll(async () => (await read()).map(t => t.tags)).toEqual(before.map(t => t.tags));
});

test("album fill, artist boundaries and per-section rule override stay consistent", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  const duo = "陣内一真, RADWIMPS";
  const solo = "陣内一真";
  const jpTitles = ["二人の出逢い", "Tamaki", "廃墟の温泉", "手当て", "キャットチェース", "すずめの涙"];
  const enTitles = ["The First Encounter", "Tamaki", "Abandoned Resort", "First Aid", "Cat Chase", "Tears of Suzume"];
  await api.json("post", "/api/tracks/edit", { items: tracks.map((track, i) => ({
    track_id: track.id, ops: [
      { op: "remove", key: "ALBUMARTIST" },
      { op: "set", key: "ALBUM", values: ["すずめの戸締まり"] },
      { op: "set", key: "ARTIST", values: [i < 2 ? duo : solo] },
      { op: "set", key: "TITLE", values: [jpTitles[i]!] },
    ],
  })) });
  await page.route("**/online-fill?**", async route => {
    try {
      const response = await route.fetch();
      const data = await response.json();
      if (new URL(route.request().url()).searchParams.has("selected_only")) {
        const offer = { source: "itunes", release: data.chosen };
        data.fields = [{ ...offer, tag: "ALBUMARTIST", track_ids: tracks.map(t => t.id), current: [],
          value: "RADWIMPS & Kazuma Jinnouchi", ticked: true, name_class: "missing",
          credits: [{ tag: "ALBUMARTIST", track_ids: tracks.map(t => t.id), original: "RADWIMPS & Kazuma Jinnouchi",
            index: 0, names: ["RADWIMPS & Kazuma Jinnouchi"], joins: [], international: [""], plural: [],
            parts: ["RADWIMPS", " & ", "Kazuma Jinnouchi"], separators: [], confirmed: false }] }];
        data.differs = tracks.map((track, i) => ({ ...offer, tag: "ARTIST", current: [i < 2 ? duo : solo],
          track_ids: [track.id], severity: "info", value: i < 2 ? "Kazuma Jinnouchi & RADWIMPS" : "Kazuma Jinnouchi",
          ticked: false, name_class: "review" }));
        data.differs.push({ ...offer, tag: "ALBUM", track_ids: tracks.map(t => t.id), current: ["すずめの戸締まり"],
          severity: "info", value: "Suzume (Motion Picture Soundtrack)", ticked: false, name_class: "review" });
        // Leave track 2 ("Tamaki") unchanged so it is added via withNameEditors; track order must stay 1..6.
        for (const [i, track] of tracks.entries()) {
          if (i === 1) continue;
          data.differs.push({ ...offer, tag: "TITLE", track_ids: [track.id], current: [jpTitles[i]!],
            severity: "info", value: enTitles[i]!, ticked: false, name_class: "review" });
        }
      }
      await route.fulfill({ response, json: data });
    } catch {
      // Ignore in-flight fetches disposed when the test closes the page.
    }
  });
  let matrixPayload: { intl_edits: { tag: string; track_ids: number[] }[]; credit_edits: { tag: string; names: string[]; track_ids: number[] }[] } | undefined;
  await page.route("**/metadata-review/preview", async route => {
    matrixPayload = route.request().postDataJSON();
    await route.fulfill({ json: { changed_tracks: tracks.length, picture_changes: 0, tracks: [], destinations: [], before: [] } });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-include-rules").uncheck();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  // Verify mode picker cards switch visibly (including under Vetro theme)
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "vetro"));
  const pairCard = page.getByTestId("norm-prep-mode-pair");
  const adoptCard = page.getByTestId("norm-prep-mode-adopt");
  await expect(pairCard).toHaveAttribute("aria-checked", "true");
  await adoptCard.click();
  await expect(adoptCard).toHaveAttribute("aria-checked", "true");
  await expect(adoptCard).toHaveAttribute("data-active", "true");
  const [adoptBorder, pairBorder] = await Promise.all([
    adoptCard.evaluate(el => getComputedStyle(el).borderColor),
    pairCard.evaluate(el => getComputedStyle(el).borderColor),
  ]);
  expect(adoptBorder).not.toBe(pairBorder);
  await pairCard.click();
  await expect(pairCard).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Enter");

  // Fill ALBUMARTIST offer appears FIRST among artists with ALBUMART label and supports direct manual editing
  const fill = page.getByRole("checkbox", { name: /Fill ALBUMARTIST/ });
  await expect(fill).toBeChecked();
  const creditsList = page.getByTestId("album-credit");
  const firstCredit = creditsList.first();
  await expect(firstCredit).toHaveAttribute("data-original", "RADWIMPS & Kazuma Jinnouchi");
  await expect(firstCredit.locator(".norm-ng-num")).toHaveText("Album Artist");
  await expect(creditsList.nth(1).locator(".norm-ng-num")).toHaveText("Artist");

  // Manually edit filled ALBUMARTIST text in place
  const albumArtistInput = firstCredit.locator("input.norm-cell-input").first();
  await albumArtistInput.fill("RADWIMPS, Kazuma Jinnouchi");
  await expect(albumArtistInput).toHaveValue("RADWIMPS, Kazuma Jinnouchi");
  await expect(firstCredit.getByRole("button", { name: "Reset" })).toBeVisible();
  await firstCredit.getByRole("button", { name: "Reset" }).click();
  await expect(albumArtistInput).toHaveValue("RADWIMPS & Kazuma Jinnouchi");

  // Confirm boundaries on ALBUMARTIST and multi-artist track credit
  const albumCredit = page.locator('[data-original="RADWIMPS & Kazuma Jinnouchi"]');
  await albumCredit.getByTestId("credit-edit").click();
  await albumCredit.getByRole("group", { name: "Join names with" }).getByRole("button", { name: ",", exact: true }).click();
  await albumCredit.getByTestId("credit-confirm").click();
  await expect(albumCredit.locator(".norm-ng-export")).toContainText("RADWIMPS, Kazuma Jinnouchi");
  await expect(albumCredit.getByRole("button", { name: "Reset" })).toBeVisible();
  await fill.uncheck();
  await expect(albumCredit).toHaveCount(0);
  await page.getByTestId("norm-section-undo").click();
  await expect(fill).toBeChecked();
  await expect(albumCredit.locator(".norm-ng-export")).toContainText("RADWIMPS, Kazuma Jinnouchi");

  const duoCredit = page.locator(`[data-original="${duo}"]`);
  await duoCredit.getByTestId("credit-edit").click();
  await duoCredit.getByTestId("credit-confirm").click();

  const translations = page.getByTestId("artist-translations");
  await expect(translations.getByRole("textbox", { name: /陣内一真/ })).toHaveValue("Kazuma Jinnouchi");
  await expect(translations.getByRole("button", { name: "Use in all matching credits" })).toHaveCount(0);
  await expect(duoCredit.locator(".norm-ng-export")).toContainText("Kazuma Jinnouchi, RADWIMPS");

  // Tracks stay strictly sorted by disc & track number (unchanged Latin track 2 stays at index 1, not moved to the end)
  const titleRows = page.locator('[data-testid="name-review"][data-tag="TITLE"]');
  await expect(titleRows).toHaveCount(6);
  const trackNums = await titleRows.locator(".norm-ng-num").allTextContents();
  expect(trackNums.map(s => s.trim())).toEqual(["1", "2", "3", "4", "5", "6"]);
  await expect(titleRows.nth(1).locator("input.norm-cell-input").first()).toHaveValue("Tamaki");

  // Album row paired automatically (JP original + EN _INTL) and supports per-section Rule override
  const albumName = page.locator('[data-testid="name-review"][data-tag="ALBUM"]');
  await expect(albumName.locator("input.norm-cell-input").first()).toHaveValue("すずめの戸締まり");
  await expect(albumName.locator("input.norm-cell-input").last()).toHaveValue("Suzume (Motion Picture Soundtrack)");
  await page.getByTestId("norm-scope-album").selectOption("fill");
  await expect(albumName.locator("input.norm-cell-input").last()).toHaveValue("");
  await page.getByTestId("norm-scope-album").selectOption("");
  await expect(albumName.locator("input.norm-cell-input").last()).toHaveValue("Suzume (Motion Picture Soundtrack)");

  // Advance to Summary: zero false pending warnings and zero ARTIST_INTL collisions with credit_edits
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  await expect(page.getByTestId("norm-summary-pending")).toHaveCount(0);
  await expect.poll(() => !!matrixPayload).toBe(true);
  const duoIds = new Set(tracks.slice(0, 2).map(t => t.id));
  expect(matrixPayload!.credit_edits.some(c => c.tag === "ARTIST" && c.track_ids.some(id => duoIds.has(id)))).toBe(true);
  expect(matrixPayload!.intl_edits.some(e => e.tag === "ARTIST" && e.track_ids.some(id => duoIds.has(id)))).toBe(false);
  expect(matrixPayload!.intl_edits.some(e => e.tag === "ALBUMARTIST")).toBe(false);

  // Manual edit persists through draft save/reload
  await page.getByTestId("norm-step-1").click();
  await albumName.locator("input.norm-cell-input").first().fill("My title");
  await page.getByTestId("norm-save").click();
  const dialog = page.getByTestId("normalization");
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await expect(albumName.locator("input.norm-cell-input").first()).toHaveValue("My title");
});

test("Pair both uses a unique Discogs album spelling for matching solo track credits", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{ tracks: { id: number; tags: Record<string, string[]> }[] }>("get", url + "/tracks")).tracks;
  const artist = "宇宙コンビニ";
  await api.json("post", "/api/tracks/edit", { items: (await read()).map(track => ({
    track_id: track.id, ops: [
      ...["ARTIST", "ALBUMARTIST"].map(key => ({ op: "set", key, values: [artist] })),
      { op: "set", key: "ALBUM", values: ["月の反射でみてた"] },
    ],
  })) });
  const settings = "/api/settings/general";
  await api.json("put", settings, { discogs_token: "solo-artist-test" });
  try {
    await page.goto("/#/album/" + album!.id);
    const open = page.getByTestId("normalize-album");
    const next = page.getByTestId("norm-next");
    await open.click();
    await next.click();
    await page.getByTestId("norm-lookup").click();
    await page.getByTestId("norm-candidate").filter({ hasText: "Uchu-Conbini" }).click();
    await next.click();
    await page.getByTestId("norm-prep-mode-pair").click();
    await page.getByTestId("norm-edition-continue").click();
    const dialog = page.getByTestId("normalization");
    await expect(page.getByTestId("credit-variant")).toHaveValue("Uchu-Conbini");
    await expect(dialog.getByText("Use in all matching credits")).toHaveCount(0);
    await expect(page.getByTestId("album-credit")).toContainText("Paired");
    await page.getByTestId("norm-save").click();
    await expect(dialog).toContainText("Draft saved");
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    await page.reload();
    await open.click();
    await expect(page.getByTestId("album-credit")).toContainText("Paired");
    await next.click();
    await next.click();
    await next.click();
    await page.getByTestId("norm-confirm-ok").click();
    await expect(dialog.getByRole("button", { name: "Undo changes" })).toBeVisible();
    const after = await read();
    expect(after).toHaveLength(6);
    for (const { tags } of after) {
      expect(tags).toMatchObject({ ARTIST: [artist], ALBUMARTIST: [artist],
        ALBUMARTIST_INTL: ["Uchu-Conbini"], ARTIST_INTL: ["Uchu-Conbini"] });
    }
    await dialog.getByRole("button", { name: "Return to workspace" }).click();
    await expect(page).toHaveURL(/#\/$/);
  } finally {
    await api.json("put", settings, { discogs_token: "" });
  }
});
