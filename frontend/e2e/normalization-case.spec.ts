import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

test("Latin edition spellings are previewed, preselected and applied to standard titles only", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{tracks:{id:number;tags:Record<string,string[]>}[]}>("get",url+"/tracks")).tracks;
  const titles = ["tree,stone", "RiverSong", "AM2:00"];
  const spellings = ["Tree, Stone", "River Song", "AM 2:00"];
  await api.json("post", "/api/tracks/edit", {items: (await read()).slice(0, 3).map((track, i) => ({
    track_id: track.id, ops: [{op:"set", key:"TITLE", values:[titles[i]]}],
  }))});
  const before = await read();
  await page.route("**/online-fill?**", async route => {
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
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  const prep = page.getByTestId("norm-edition-preparation");
  await expect(prep.getByText("Edition spellings").locator("..")).toContainText("3");
  await expect(prep.getByText("Tracks with alternate titles").locator("..")).toContainText("4 of 6");
  await page.getByTestId("norm-edition-continue").click();
  await page.getByTestId("norm-step-3").click();
  const dialog = page.getByTestId("normalization");
  const rows = dialog.getByRole("row").filter({hasText:"Style only"});
  await expect(rows).toHaveCount(3);
  await checkMobileThemes(page, async () => {
    await expect(page.getByTestId("norm-group-style")).toBeChecked();
    await expect(page.getByTestId("norm-group-warning")).not.toBeChecked();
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
  const first = rows.first().getByRole("checkbox");
  await expect(first).toBeChecked();
  for (const [index, title] of spellings.entries()) {
    await expect(rows.nth(index).getByRole("textbox")).toHaveValue(title);
  }
  await rows.first().getByText("Use as international", { exact: true }).click();
  await expect(rows.first().getByRole("textbox").first()).toHaveValue("");
  await expect(rows.first().getByRole("textbox").first()).toHaveAttribute("placeholder", /tree,stone/);
  await expect(rows.first().getByRole("checkbox").first()).not.toBeChecked();
  await expect(rows.first().getByRole("checkbox").last()).toBeChecked();
  await rows.first().getByText("Use as primary", { exact: true }).click();
  await expect(rows.first().getByRole("checkbox").first()).toBeChecked();
  await expect(rows.first().getByRole("checkbox").last()).not.toBeChecked();
  await page.getByTestId("norm-section-undo").click();
  await page.getByTestId("norm-section-undo").click();
  const select = page.getByTestId("norm-select-all");
  const deselect = page.getByTestId("norm-deselect-all");
  const pending = dialog.getByRole("checkbox", { name: "Needs review only" });
  await page.getByTestId("norm-group-warning").check();
  await pending.check();
  await expect(rows).toHaveCount(0);
  await deselect.click();
  await expect(rows).toHaveCount(3);
  await pending.uncheck();
  await expect(first).not.toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).not.toBeChecked();
  await select.click();
  await first.uncheck();
  await expect(first).not.toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  await page.getByTestId("norm-step-2").click();
  await page.getByTestId("norm-step-3").click();
  await expect(first).not.toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  const undo = page.getByTestId("norm-section-undo");
  const clear = page.getByTestId("norm-section-clear");
  await page.getByTestId("norm-step-2").click();
  const label = dialog.getByRole("row").filter({hasText: "LABEL"}).first().locator("input.input");
  await label.fill("Independent Label");
  await page.getByTestId("norm-step-3").click();
  await undo.click();
  await expect(first).toBeChecked();
  await undo.click();
  await expect(rows.nth(1).getByRole("checkbox")).not.toBeChecked();
  await select.click();
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Independent Label");
  await deselect.click();
  await expect(label).toHaveValue("Independent Label");
  await select.click();
  await expect(label.locator("xpath=ancestor::tr").getByRole("checkbox")).toBeChecked();
  await clear.click();
  await expect(label).toHaveValue("Aurora Records");
  await undo.click();
  await expect(label).toHaveValue("Independent Label");
  await page.getByTestId("norm-step-3").click();
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", {name: "Close", exact: true}).click();
  await page.getByTestId("normalize-album").click();
  await expect(undo).toBeDisabled();
  await expect(rows.first()).not.toContainText("TITLE_INTL");
  await page.getByTestId("norm-group-warning").check();
  await page.getByTestId("norm-group-style").uncheck();
  await expect(page.getByTestId("norm-group-warning")).toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).not.toBeChecked();
  await undo.click();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Independent Label");
  expect((await read()).map(t => [t.id, t.tags])).toEqual(before.map(t => [t.id, t.tags]));
});

test("artist spellings are opt-in for international names and can be toggled together", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const tracks = (await api.json<{tracks:{id:number;tags:Record<string,string[]>}[]}>(
    "get", "/api/albums/" + album!.id + "/tracks")).tracks;
  await page.route("**/online-fill?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    if (new URL(route.request().url()).searchParams.has("selected_only")) {
      data.differs = tracks.slice(0, 2).map(track => ({
        tag: "ARTIST", current: track.tags.ARTIST, track_ids: [track.id], severity: "info",
        source: "musicbrainz", release: data.chosen, value: "New Artist", ticked: false, name_class: "review",
      }));
    }
    await route.fulfill({response, json: data});
  });
  await page.route("**/intl-titles?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    for (const credit of data.artist_credits) {
      credit.suggestions = { [credit.original]: [{
        proposal_id: credit.tag + "-proposal", source: "musicbrainz", release: data.chosen, kind: "official",
        value: "YUKI TANAKA", confidence: "full", style_only: true, edition_style: true,
      }] };
    }
    await route.fulfill({ response, json: data });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-edition-continue").click();
  const standard = page.getByTestId("credit-offer").filter({hasText:"New Artist"});
  await expect(standard).toHaveCount(1);
  const group = standard.getByRole("checkbox").first();
  await group.check();
  await standard.locator("summary").first().click();
  const individual = standard.locator("details input");
  await expect(individual).toHaveCount(2);
  await expect(individual.first()).toBeChecked();
  await individual.last().uncheck();
  await expect(group).toHaveJSProperty("indeterminate", true);
  await group.check();
  await group.uncheck();
  await expect(individual.last()).not.toBeChecked();
  const variant = page.getByTestId("credit-variant").first();
  await expect(variant).toHaveValue("");
  await page.getByTestId("norm-select-all").click();
  await expect(variant).toHaveValue("YUKI TANAKA");
  await page.getByTestId("norm-deselect-all").click();
  await expect(variant).toHaveValue("");
  await page.getByTestId("norm-step-2").click();
  await page.getByTestId("norm-step-1").click();
  await expect(variant).toHaveValue("");
  await page.getByTestId("norm-select-all").click();
  await expect(variant).toHaveValue("YUKI TANAKA");
  await page.getByTestId("norm-section-undo").click();
  await expect(variant).toHaveValue("");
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
  await page.getByTestId("album-guide-options").click();
  await page.getByTestId("guide-step-artists").click();
  await expect(page.getByTestId("album-credit")).toHaveCount(1);
  await page.getByTestId("credit-variant").fill("Uchu Conbini");
  await page.getByTestId("norm-step-2").click();
  const albumName = page.getByTestId("name-review").first();
  await albumName.getByText("Add international variant").click();
  await albumName.getByRole("textbox").last().fill("Luna");
  await page.getByTestId("norm-step-3").click();
  const first = page.getByTestId("name-review").first();
  await first.getByRole("textbox").first().fill(title);
  await page.getByTestId("norm-save").click();
  const dialog = page.getByTestId("normalization");
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await expect(first.getByRole("textbox").first()).toHaveValue(title);
  await page.getByTestId("norm-step-5").click();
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

test("album fill and track replacements stay separate after splitting and resetting a credit", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  const duo = "陣内一真, RADWIMPS";
  const solo = "陣内一真";
  await api.json("post", "/api/tracks/edit", { items: tracks.map((track, i) => ({
    track_id: track.id, ops: [{ op: "remove", key: "ALBUMARTIST" }, { op: "set", key: "ALBUM", values: ["すずめの戸締まり"] },
      { op: "set", key: "ARTIST", values: [i < 2 ? duo : solo] }],
  })) });
  await page.route("**/online-fill?**", async route => {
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
    }
    await route.fulfill({ response, json: data });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-include-rules").uncheck();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-edition-continue").click();
  const fill = page.getByRole("checkbox", { name: /Fill ALBUMARTIST/ });
  await expect(fill).toBeChecked();
  const albumCredit = page.locator('[data-original="RADWIMPS & Kazuma Jinnouchi"]');
  await albumCredit.getByTestId("credit-edit").click();
  await albumCredit.getByTestId("credit-confirm").click();
  await expect(albumCredit.getByRole("button", { name: "Reset" })).toBeVisible();
  await fill.uncheck();
  await expect(albumCredit).toHaveCount(0);
  await page.getByTestId("norm-section-undo").click();
  await expect(fill).toBeChecked();
  await page.getByTestId("norm-save").click();
  const dialog = page.getByTestId("normalization");
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await expect(albumCredit.getByRole("button", { name: "Reset" })).toBeVisible();
  const pair = page.locator(`[data-original="${duo}"]`);
  const individual = page.locator(`[data-original="${solo}"]`);
  const replacement = pair.getByRole("checkbox", { name: /Replace ARTIST/ });
  await expect(replacement).toBeEnabled();
  await pair.getByTestId("credit-edit").click();
  await pair.getByTestId("credit-confirm").click();
  await expect(pair.getByTestId("credit-offer")).toContainText("Your edit applies here");
  await expect(pair.getByTestId("credit-offer").locator("input")).toHaveCount(0);
  await expect(individual.getByRole("checkbox", { name: /Replace ARTIST/ })).toBeEnabled();
  await page.getByTestId("credit-variant").first().fill("Kazuma Jinnouchi");
  await expect(individual.getByTestId("credit-offer").locator("input")).toHaveCount(0);
  await pair.getByRole("button", { name: "Reset" }).click();
  await expect(replacement).toBeEnabled();
  await expect(fill).toBeChecked();
  await page.getByTestId("norm-step-2").click();
  const albumName = page.getByTestId("name-review").filter({ hasText: "Suzume" });
  const primary = albumName.getByRole("textbox").first();
  await expect(primary).toHaveValue("");
  await expect(primary).toHaveAttribute("placeholder", /すずめの戸締まり/);
  await albumName.getByText("Use as primary", { exact: true }).click();
  await expect(primary).toHaveValue("Suzume (Motion Picture Soundtrack)");
  await albumName.getByText("Use as international", { exact: true }).click();
  await expect(primary).toHaveValue("");
  await expect(albumName.getByRole("textbox").last()).toHaveValue("Suzume (Motion Picture Soundtrack)");
  await primary.fill("My title");
  await albumName.getByRole("checkbox").first().uncheck();
  await expect(primary).toHaveValue("My title");
});
