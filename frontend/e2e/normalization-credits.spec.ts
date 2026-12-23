import fs from "node:fs";
import path from "node:path";
import type { AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

for (const online of [true, false]) test(online
  ? "checked solo variants survive both collaboration orders, punctuation, draft and apply"
  : "one translation follows all 14 solo and shared credits while the album join stays independent", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "OTOTOY-"));
  const file = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
  const original = "RADWIMPS & Kazuma Jinnouchi";
  const solo = "陣内一真";
  const artists = [
    ...Array(14).fill("RADWIMPS"), ...Array(8).fill(solo),
    ...Array(4).fill(solo + ", RADWIMPS"), ...Array(2).fill("RADWIMPS, " + solo), "RADWIMPS, 十明",
  ] as string[];
  try {
    artists.forEach((_, i) => fs.copyFileSync(file, path.join(root, `1_${String(i+1).padStart(2, "0")}_Song.flac`)));
    await api.openWorkspace(path.basename(root));
    const [album] = await api.albums();
    const read = async () => (await api.json<AlbumTracks>("get", `/api/albums/${album!.id}/tracks`)).tracks;
    const tracks = await read();
    expect(tracks).toHaveLength(29);
    await api.json("post", "/api/tracks/edit", { items: tracks.map((track, i) => ({
      track_id: track.id, ops: Object.entries({
        ALBUM: "すずめの戸締まり", ALBUMARTIST: original, ARTIST: artists[i]!, TITLE: "Song " + (i+1), TRACKNUMBER: String(i+1),
      }).map(([key, value]) => ({ op: "set", key, values: [value] })),
    })) });
    const before = await read();
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    if (online) await page.route("**/online-fill?**", async route => {
      const response = await route.fetch();
      const data = await response.json();
      if (new URL(route.request().url()).searchParams.has("selected_only")) {
        data.fields = [];
        data.differs = tracks.flatMap((track, i) => {
          const current = artists[i]!;
          if (current === "RADWIMPS") return [];
          const value = current.includes("十明") ? "RADWIMPS" : current.replace(solo, "Kazuma Jinnouchi").replace(", ", " & ");
          return [{ source: "itunes", release: data.chosen, tag: "ARTIST", current: [current], track_ids: [track.id],
            severity: "info", value, ticked: false, name_class: "review" }];
        });
      }
      await route.fulfill({ response, json: data });
    });
    await page.goto("/#/album/" + album!.id + "?review=normalize");
    const id = (name: string) => page.getByTestId("norm-" + name);
    const next = () => id("next").click();
    await Promise.race([id("include-rules").waitFor(), id("use-local").waitFor()]);
    if (await id("include-rules").isVisible()) {
      await id("include-rules").uncheck();
      await next();
    }
    if (online) {
      await id("lookup").click();
      await id("candidate").first().click();
      await next();
      await id("edition-continue").click();
    } else {
      await next();
      await Promise.race([id("local-continue").waitFor(), id("names-review").waitFor()]);
      if (await id("local-continue").isVisible()) await id("local-continue").click();
    }

    const row = (name: string) => page.locator(`[data-original="${name}"]`);
    const albumRow = row(original);
    await albumRow.getByTestId("credit-edit").click();
    await expect(albumRow.getByTestId("credit-mark")).toHaveAttribute("aria-pressed", "true");
    const customSplit = albumRow.getByTestId("credit-separator");
    await page.setViewportSize({ width: 390, height: 844 });
    await customSplit.check();
    await expect(albumRow.getByLabel("Separator", { exact: true })).toHaveValue("&");
    const separator = albumRow.getByLabel("Separator", { exact: true });
    await separator.fill("|");
    await expect(albumRow.getByTestId("credit-confirm")).toBeDisabled();
    await separator.fill("& K");
    await expect(albumRow.getByRole("textbox", { name: "Custom" })).toHaveValue(" & K");
    await expect(albumRow.getByTestId("credit-composition")).toHaveText(original);
    await customSplit.uncheck();
    const joins = albumRow.getByRole("group", { name: "Join names with" });
    await expect(joins.getByRole("button", { name: "&", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(joins.getByRole("button", { name: "Original" })).toHaveCount(0);
    await joins.getByRole("button", { name: ",", exact: true }).click();
    const result = albumRow.getByTestId("credit-composition");
    await expect(result).toHaveText("RADWIMPS, Kazuma Jinnouchi");
    await joins.getByRole("button", { name: "Custom" }).click();
    await joins.getByRole("textbox").fill(" / ");
    await expect(result).toHaveText("RADWIMPS / Kazuma Jinnouchi");
    await joins.getByRole("button", { name: "&", exact: true }).click();
    await expect(result).toHaveText(original);
    await albumRow.getByTestId("credit-manual").click();
    await albumRow.getByTestId("credit-join").fill(",");
    await expect(result).toHaveText("RADWIMPS, Kazuma Jinnouchi");
    const literal = albumRow.getByLabel("Keep spacing exactly as typed");
    await literal.check();
    await expect(result).toHaveText("RADWIMPS,Kazuma Jinnouchi");
    await literal.uncheck();
    await expect(result).toHaveText("RADWIMPS, Kazuma Jinnouchi");
    await albumRow.getByTestId("credit-boundaries").click();
    await joins.getByRole("button", { name: ",", exact: true }).click();
    await albumRow.getByTestId("credit-confirm").click();
    await page.setViewportSize({ width: 1320, height: 900 });
    for (const name of [solo + ", RADWIMPS", "RADWIMPS, " + solo, "RADWIMPS, 十明"]) {
      await row(name).getByTestId("credit-edit").click();
      if (online && name.includes(solo)) {
        if (name.startsWith("RADWIMPS")) {
          await row(name).getByRole("group", { name: "Join names with" }).getByRole("button", { name: ";", exact: true }).click();
        }
        const expected = name.startsWith(solo) ? "Kazuma Jinnouchi, RADWIMPS" : "RADWIMPS; Kazuma Jinnouchi";
        await expect(row(name).getByTestId("credit-intl-preview")).toHaveText(expected);
        await row(name).getByTestId("credit-confirm").click();
        await expect(row(name).locator(".norm-ng-export")).toContainText(expected);
      } else {
        await row(name).getByTestId("credit-confirm").click();
      }
    }
    const names = page.getByTestId("artist-translations");
    await expect(names.getByTestId("credit-variant")).toHaveCount(2);
    await expect(names).toContainText("14 tracks");
    if (online) {
      const duo = row("RADWIMPS, 十明");
      await id("filter-check").click();
      await expect(duo.locator(".norm-ng-status")).toContainText("Missing international name");
      await duo.getByRole("button", { name: "Use original" }).click();
      await expect(duo).toHaveCount(0);
      await id("filter-all").click();
      await duo.getByTestId("credit-edit").click();
      await duo.getByTestId("credit-inline-variant").fill("Toaka");
      await expect(duo.getByTestId("credit-intl-preview")).toHaveText("RADWIMPS, Toaka");
      await duo.getByTestId("credit-confirm").click();
      await expect(names.getByRole("textbox", { name: /十明/ })).toHaveValue("Toaka");
    }
    await row("RADWIMPS").getByRole("button", { name: "Edit the variant for RADWIMPS" }).click();
    await expect(names.getByRole("textbox", { name: /RADWIMPS/ })).toBeFocused();
    await names.getByLabel("Also show Latin names").uncheck();
    await expect(row(solo).getByTestId("credit-variant")).toHaveCount(0);
    await row(solo).getByRole("button", { name: "Edit the variant for " + solo }).click();
    const kazuma = names.getByRole("textbox", { name: new RegExp(solo) });
    await expect(kazuma).toBeFocused();
    if (!online) {
      await kazuma.fill("Kazuma Jinnouchi");
      await names.getByRole("textbox", { name: /十明/ }).fill("Toaka");
    }
    await expect(row(solo + ", RADWIMPS")).toContainText("Kazuma Jinnouchi, RADWIMPS");
    await expect(row("RADWIMPS, " + solo)).toContainText(online ? "RADWIMPS; Kazuma Jinnouchi" : "RADWIMPS, Kazuma Jinnouchi");
    await id("save").click();
    const dialog = page.getByTestId("normalization");
    await expect(dialog).toContainText("Draft saved");
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("normalize-album").click();
    await expect(kazuma).toHaveValue("Kazuma Jinnouchi");
    await next();
    await next();
    await expect(id("matrix")).toBeVisible();
    await expect(id("matrix").getByRole("columnheader", { name: /^ARTISTS_INTL/ })).toBeVisible();
    expect((await read()).map(t => t.tags)).toEqual(before.map(t => t.tags));
    await next();
    await id("confirm-ok").click();
    const undo = dialog.getByRole("button", { name: "Undo changes" });
    await expect(undo).toBeVisible();
    for (const track of await read()) {
      const source = before.find(t => t.id === track.id)!.tags.ARTIST![0]!;
      const artist = online && source === "RADWIMPS, " + solo ? "RADWIMPS; " + solo : source;
      expect(track.tags.ARTIST).toEqual([artist]);
      const members = track.tags.ARTISTS;
      expect(track.tags.ARTISTS_INTL).toEqual(members?.map(name =>
        name === solo ? "Kazuma Jinnouchi" : name === "十明" ? "Toaka" : name));
      expect(track.tags.ALBUMARTIST).toEqual(["RADWIMPS, Kazuma Jinnouchi"]);
      expect(track.tags.ARTIST_INTL).toEqual(artist === "RADWIMPS" ? undefined :
        [artist.replace(solo, "Kazuma Jinnouchi").replace("十明", "Toaka")]);
    }
    await undo.click();
    await expect.poll(async () => (await read()).map(t => t.tags)).toEqual(before.map(t => t.tags));
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
