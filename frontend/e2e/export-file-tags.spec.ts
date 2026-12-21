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
  await page.getByTestId("plan-rows").locator("summary").click();
  const table = page.getByTestId("plan-table");
  const flac = table.getByTestId("plan-destination-tags").filter({ hasText: /風 \(Wind\)\.flac$/ });
  const mp3 = table.getByTestId("plan-destination-tags").filter({ hasText: /Wind\.mp3$/ });
  const source = table.getByRole("row").filter({ has: page.getByRole("button", { name: /tag FLAC.*風 \(Wind\)\.flac$/ }) }).getByTestId("plan-row-open");
  const drawer = page.getByTestId("track-tags-drawer");
  const tags = drawer.getByTestId("track-tags-list");
  const title = tags.locator('[data-tag="TITLE" i] dd');
  const intl = tags.locator('[data-tag="TITLE_INTL" i] dd');
  const original = tags.locator('[data-tag="TITLE_ORIGINAL" i] dd');
  await expect(flac.locator("..").getByTestId("listen-export")).toBeVisible();
  await source.focus();
  await page.keyboard.press("Enter");
  await expect(drawer.getByRole("heading", { name: "Tag originali della sorgente" })).toBeFocused();
  await expect(drawer.getByTestId("track-tags-path")).toHaveText((await source.textContent())!.trim());
  await expect(title).toHaveText(sourceTitle);
  await expect(intl).toHaveCount(0);
  await expect(drawer.getByTestId("scrobble-check")).toHaveCount(0);
  expect(seen).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(source).toBeFocused();

  await flac.click();
  await expect(drawer.getByRole("heading", { name: "Tag previsti per la destinazione" })).toBeFocused();
  await expect(drawer.getByTestId("track-tags-path")).toHaveText((await flac.textContent())!.trim());
  await expect(title).toHaveText("風 (Wind)");
  await expect(intl).toHaveText("Wind");
  await expect(drawer.getByTestId("scrobble-check")).toContainText("L’esportazione combina i nomi in TITLE.");
  await expect(drawer).toContainText("I valori ReplayGain o R128 verranno calcolati durante l’esportazione.");
  await expect(flac).toHaveAttribute("aria-expanded", "true");
  await mp3.click();
  await expect(flac).toHaveAttribute("aria-expanded", "false");
  await expect(mp3).toHaveAttribute("aria-expanded", "true");
  await expect(drawer.getByTestId("track-tags-path")).toHaveText((await mp3.textContent())!.trim());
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

  await mp3.press("Enter");
  await expect(title).toHaveText("Wind");
  await page.getByTestId("export-step-1").getByRole("checkbox", { name: "FLAC", exact: true }).uncheck();
  await expect(drawer).toHaveCount(0);
  await expect(mp3).toBeEnabled();
  await expect(mp3).toHaveAttribute("aria-expanded", "false");
});

test("the planned folder tree opens details of a selected track", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("plan-rows").locator("summary").click();
  await page.getByText("Albero cartelle", { exact: true }).click();
  const tree = page.getByTestId("export-tree");
  const file = tree.getByTestId("tree-file").filter({ hasText: /\.flac$/i }).first();
  await file.evaluate(node => {
    for (let parent = node.parentElement; parent; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) parent.open = true;
    }
  });
  await file.click();
  await expect(tree.getByTestId("tree-details")).toContainText((await file.textContent())!);
  const details = tree.getByTestId("tree-details");
  await expect(details.getByRole("button", { name: /Ascolta in anteprima FLAC/ })).toBeVisible();
  await details.getByRole("button", { name: "Mostra i tag previsti per la destinazione" }).click();
  const drawer = page.getByTestId("track-tags-drawer");
  await expect(drawer.getByRole("heading", { name: "Tag previsti per la destinazione" })).toBeVisible();
  await expect(drawer.getByTestId("track-tags-list")).toBeVisible();
});
