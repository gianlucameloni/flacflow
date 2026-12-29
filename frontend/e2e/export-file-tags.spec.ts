import type { ExportProfile, TrackView } from "../src/api/types";
import { expect, test } from "./fixtures";

test("export filenames distinguish the scanned source tags from each destination's planned tags", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: TrackView[] }>("get", `/api/albums/${album!.id}/tracks`);
  const track = tracks[0]!;
  const sourceTitle = Object.entries(track.original_tags).find(([key]) => key.toUpperCase() === "TITLE")![1][0]!;
  await api.json("post", "/api/tracks/edit", { items: [{
    track_id: track.id,
    ops: [
      { op: "set", key: "TITLE", values: ["風"] },
      { op: "set", key: "TITLE_INTL", values: ["Wind"] },
    ],
  }] });
  const [profile] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile!.id}`, {
    ...profile,
    flac: { ...profile!.flac, enabled: true, intl_titles: "compose", replaygain: "track" },
    mp3: { ...profile!.mp3, enabled: true, intl_titles: "off", replaygain: "off" },
  });
  await page.goto("/#/settings?tab=export&section=profiles");
  const flacSettings = page.getByTestId("advanced-flac");
  await flacSettings.locator("summary").click();
  const flacPrimary = flacSettings.getByTestId("intl-primary-flac");
  const flacPreserve = flacSettings.getByTestId("intl-preserve-flac");
  await expect(flacPrimary).toHaveValue("combined");
  await expect(flacPreserve).toHaveValue("none");
  await flacPreserve.selectOption("alternative");
  await expect(flacSettings.getByTestId("intl-example-flac").locator('[data-tag="TITLE_INTL"] dd')).toHaveText("Wind");
  // Unified preview supports switching to bilingual collaboration & single-script band examples plus quick presets
  await flacSettings.getByTestId("export-preview-sample-flac-collab").click();
  await expect(flacSettings.getByTestId("intl-example-flac").locator('[data-tag="ARTISTS"] dd')).toContainText("RADWIMPS");
  await flacSettings.getByTestId("export-preview-sample-flac-mono").click();
  await expect(flacSettings.getByTestId("intl-example-flac").locator('[data-tag="ARTIST"] dd')).toHaveText("Earth, Wind & Fire");
  await expect(flacSettings.getByTestId("intl-example-flac").locator('[data-tag="TITLE_ORIGINAL"]')).toHaveCount(0);
  await flacSettings.getByTestId("export-preview-sample-flac-default").click();
  await expect(flacSettings.getByTestId("export-preview-compare-flac")).toContainText("MP3");
  const mp3Settings = page.getByTestId("advanced-mp3");
  await mp3Settings.locator("summary").click();
  const mp3Primary = mp3Settings.getByTestId("intl-primary-mp3");
  const mp3Preserve = mp3Settings.getByTestId("intl-preserve-mp3");
  await expect(mp3Primary).toHaveValue("original");
  await expect(mp3Preserve).toHaveValue("none");
  await mp3Settings.getByTestId("intl-preset-mp3-intl_keep").click();
  await expect(mp3Primary).toHaveValue("international");
  await expect(mp3Preserve).toHaveValue("alternative");
  await expect(mp3Settings.getByTestId("intl-example-mp3").locator('[data-tag="TITLE_ORIGINAL"] dd')).toHaveText("風");
  await expect(mp3Settings.getByTestId("intl-example-path-mp3")).toContainText("Wind.mp3");
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await page.reload();
  if (!(await flacPrimary.isVisible())) await flacSettings.locator("summary").click();
  if (!(await mp3Primary.isVisible())) await mp3Settings.locator("summary").click();
  await expect(flacPrimary).toHaveValue("combined");
  await expect(flacPreserve).toHaveValue("alternative");
  await expect(mp3Primary).toHaveValue("international");
  await expect(mp3Preserve).toHaveValue("alternative");

  const seen: { track_id: number; destination: string }[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/export/plan/tags") {
      const { track_id, destination } = request.postDataJSON();
      seen.push({ track_id, destination });
    }
  });
  await page.goto(`/#/export?only=${album!.id}`);
  await expect(page.getByTestId("start-export")).toBeEnabled();
  const outputs = page.getByTestId("plan-destination-tags");
  const flac = outputs.and(page.getByRole("button", { name: /風 \(Wind\)\.flac$/ }));
  const mp3 = outputs.and(page.getByRole("button", { name: /Wind\.mp3$/ }));
  const line = page.getByTestId("plan-line").filter({ has: flac });
  const drawer = page.getByTestId("track-tags-drawer");
  const tags = drawer.getByTestId("track-tags-list");
  const title = tags.locator('[data-tag="TITLE" i] dd:not([data-before])');
  const before = tags.locator('[data-tag="TITLE" i] [data-before]');
  const intl = tags.locator('[data-tag="TITLE_INTL" i] dd');
  const original = tags.locator('[data-tag="TITLE_ORIGINAL" i] dd');
  await expect(line.getByTestId("listen-export")).toHaveCount(2);
  await expect(line).toContainText("MP3: 01. Wind");
  expect(seen).toEqual([]);

  await flac.click();
  await expect(drawer.getByRole("heading", { name: "Tag previsti per la destinazione" })).toBeFocused();
  await expect(drawer.getByTestId("track-tags-path")).toHaveText(/風 \(Wind\)\.flac$/);
  await expect(title).toHaveText("風 (Wind)");
  await expect(before).toHaveText(`Prima: ${sourceTitle}`);
  await expect(drawer.getByText("01. 風 (Wind).flac", { exact: true })).toBeVisible();
  await expect(drawer.getByTestId("track-tags-source")).toBeHidden();
  await drawer.getByText("Destinazione e file di origine").click();
  await expect(drawer.getByTestId("track-tags-source")).toBeVisible();
  await expect(drawer.getByTestId("track-tags-source")).toContainText(track.rel_path);
  await expect(intl).toHaveText("Wind");
  await expect(drawer.getByTestId("scrobble-check")).toContainText("L’esportazione combina i nomi in TITLE.");
  await expect(drawer).toContainText("I valori ReplayGain o R128 verranno calcolati durante l’esportazione.");
  await expect(flac).toHaveAttribute("aria-expanded", "true");
  await drawer.getByRole("radio", { name: "MP3" }).click();
  await expect(flac).toHaveAttribute("aria-expanded", "false");
  await expect(mp3).toHaveAttribute("aria-expanded", "true");
  await expect(drawer.getByTestId("track-tags-path")).toHaveText(/Wind\.mp3$/);
  await expect(title).toHaveText("Wind");
  await expect(intl).toHaveCount(0);
  await expect(original).toHaveText("風");
  await expect(drawer.getByTestId("scrobble-check")).toContainText("ARTIST e TITLE contengono entrambi un valore.");
  await expect(drawer).not.toContainText("I valori ReplayGain");
  await expect(drawer.locator("input, textarea")).toHaveCount(0);
  expect(seen).toEqual([{ track_id: track.id, destination: "flac" }, { track_id: track.id, destination: "mp3" }]);
  await page.getByTestId("track-tags-close").click();
  await expect(drawer).toHaveCount(0);
  await expect(mp3).toBeFocused();

  // The track name opens the first format on screen, and the arrows move along the album.
  await line.getByTestId("plan-file").press("Enter");
  await expect(title).toHaveText("風 (Wind)");
  await drawer.getByRole("button", { name: "Traccia successiva" }).click();
  await expect(drawer.getByTestId("track-tags-path")).toContainText("/02. ");
  await expect(line.getByTestId("plan-file")).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);

  await mp3.press("Enter");
  await expect(title).toHaveText("Wind");
  await page.getByTestId("export-step-1").getByRole("checkbox", { name: "FLAC", exact: true }).uncheck();
  await expect(drawer).toHaveCount(0);
  await expect(mp3).toBeEnabled();
  await expect(mp3).toHaveAttribute("aria-expanded", "false");
});

test("all albums and folders start open, and the format choice narrows both views", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  await page.goto("/#/export");
  const files = page.getByTestId("plan-rows");
  const albums = files.getByTestId("plan-album");
  await expect(albums.first()).toBeVisible();
  const card = albums.first();
  await expect(card.locator(".export-head")).toBeVisible();
  await expect(card.locator(".export-format").first()).toBeHidden();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(card.locator(".export-head")).toBeHidden();
  await expect(card.locator(".export-format").first()).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 900 });
  const total = await albums.count();
  expect(total).toBeGreaterThan(1);
  await expect(albums.locator("h4 button[aria-expanded=true]")).toHaveCount(total);
  await files.getByRole("button", { name: "Comprimi tutti" }).click();
  await expect(files.getByTestId("plan-line")).toHaveCount(0);
  await files.getByRole("button", { name: "Espandi tutti" }).click();
  await expect(files.getByTestId("plan-line").first()).toBeVisible();

  await files.getByRole("radio", { name: "FLAC", exact: true }).click();
  await expect(files.getByTestId("plan-file").first()).toHaveText(/\.flac$/);
  await expect(files.locator('[data-path$=".mp3"]')).toHaveCount(0);

  await files.getByRole("radio", { name: "Cartelle" }).click();
  const file = files.getByTestId("tree-file").filter({ hasText: /\.flac/ }).first();
  await expect(file).toBeVisible();
  await expect(file.getByRole("button", { name: /Ascolta in anteprima FLAC/ })).toBeVisible();
  await file.getByRole("button", { name: /\.flac$/ }).first().click();
  const drawer = page.getByTestId("track-tags-drawer");
  await expect(drawer.getByRole("heading", { name: "Tag previsti per la destinazione" })).toBeFocused();
  await expect(drawer.getByTestId("track-tags-list")).toBeVisible();
  // Moving to a single format keeps the panel on the same track.
  await files.getByRole("radio", { name: "MP3", exact: true }).click();
  await expect(drawer.getByTestId("track-tags-path")).toHaveText(/\.mp3$/);
});

test("the tag panel says when an existing file keeps its own tags, and the list stays put", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.route("**/api/export/plan", async route => {
    const response = await route.fetch();
    const plan = await response.json();
    for (const item of plan.items) if (item.destination === "mp3") item.exists = true;
    await route.fulfill({ response, json: { ...plan, existing_count: plan.items.filter((i: { exists: boolean }) => i.exists).length } });
  });
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto("/#/export");
  const mp3 = page.getByTestId("plan-destination-tags").and(page.getByRole("button", { name: /\.mp3$/ })).last();
  await expect(mp3).toContainText("Da saltare");
  await mp3.scrollIntoViewIfNeeded();
  await expect(page.getByTestId("start-export")).toBeInViewport();
  const top = (await mp3.boundingBox())!.y;
  await mp3.click();
  const drawer = page.getByTestId("track-tags-drawer");
  await expect(drawer.getByRole("heading", { name: "Tag previsti, non scritti" })).toBeFocused();
  await expect(drawer).toContainText("verrà saltato");
  expect(Math.abs((await mp3.boundingBox())!.y - top)).toBeLessThan(2);
  const panel = (await drawer.boundingBox())!;
  const button = (await mp3.boundingBox())!;
  expect(button.x + button.width).toBeLessThanOrEqual(panel.x);
  await page.getByTestId("plan-conflicts").getByRole("radio", { name: "Sovrascrivi" }).check();
  await expect(drawer).toContainText("sostituirà quello già presente");
});

test("filtering follows matching formats and keeps collapse choices separate", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.route("**/api/export/plan", async route => {
    const response = await route.fetch();
    const plan = await response.json();
    for (const item of plan.items) {
      item.exists = item.path.endsWith("01. Prism.flac") || item.path.endsWith("02. Refraction.mp3");
    }
    await route.fulfill({ response, json: { ...plan, existing_count: 2 } });
  });
  await page.setViewportSize({ width: 1152, height: 800 });
  await page.goto("/#/export");
  const files = page.getByTestId("plan-rows");
  const lines = files.getByTestId("plan-line");
  const heading = files.locator("h4 button");
  await expect(lines).toHaveCount(3);
  await files.getByRole("button", { name: "Da saltare 2" }).click();
  await expect(page.getByTestId("preview-results")).toHaveText("File corrispondenti: 2 su 6");
  await lines.first().getByTestId("plan-file").click();
  const panel = page.getByTestId("track-tags-drawer");
  const path = panel.getByTestId("track-tags-path");
  await expect(path).toBeVisible();
  await expect(path).toHaveText(/Prism\.flac$/);
  await panel.getByRole("button", { name: "Traccia successiva" }).click();
  await expect(path).toHaveText(/Refraction\.mp3$/);
  const last = (await files.getByTestId("plan-output").last().boundingBox())!;
  expect(last.x + last.width).toBeLessThanOrEqual((await panel.boundingBox())!.x);
  await files.getByRole("textbox").fill("no matches");
  await expect(panel).toHaveCount(0);
  await files.getByRole("textbox").fill("Prism");
  await heading.click();
  await expect(lines).toHaveCount(0);
  await files.getByRole("button", { name: "Mostra tutto" }).click();
  await expect(lines).toHaveCount(3);
});

test("omissions alone count as differences and remain reachable with enlarged text", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: TrackView[] }>("get", `/api/albums/${album!.id}/tracks`);
  await page.route("**/api/export/plan/tags", async route => {
    const response = await route.fetch();
    const tags = { ...tracks[0]!.original_tags };
    for (const key of Object.keys(tags)) if (key.toUpperCase() === "DATE") delete tags[key];
    await route.fulfill({ response, json: { ...await response.json(), tags } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/export");
  await page.getByTestId("plan-file").first().click();
  const panel = page.getByTestId("track-tags-drawer");
  await expect(panel.getByTestId("track-tags-count")).toContainText("Tag esclusi: 1");
  await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
  await panel.getByRole("button", { name: "Solo differenze" }).click();
  await expect(panel.getByText("Nessuna differenza dall’origine.")).toHaveCount(0);
  const date = panel.locator('[data-dropped="DATE"]');
  await date.scrollIntoViewIfNeeded();
  await expect(date).toBeInViewport();
});
