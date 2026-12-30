import type { AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

test("the album guide resumes the same draft and opens a separate whole-album rules preview", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const id = album!.id;
  const getTracks = () => api.json<AlbumTracks>("get", `/api/albums/${id}/tracks`);
  const { tracks } = await getTracks();
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map(track => ({ track_id: track.id, ops: [{ op: "remove", key: "DATE" }, { op: "remove", key: "YEAR" }] })),
  });
  await page.goto("/#/album/" + id);
  const header = page.getByTestId("album-header");
  await expect(header).toContainText("Use the guide to complete DATE.");
  await expect(header).toContainText("Rules would fill ALBUMARTIST");
  const preview = page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
  await page.getByTestId("album-guide-options").click();
  await page.getByTestId("album-rules-only").click();
  expect((await preview).postDataJSON()).toMatchObject({ album_ids: [id] });
  await page.keyboard.press("Escape");
  const open = header.getByTestId("normalize-album");
  await open.click();
  const rules = page.getByTestId("norm-include-rules");
  const baseline = page.getByTestId("norm-rule-baseline");
  const details = baseline.getByTestId("norm-rule-details");
  await details.click();
  await expect(baseline.locator("details[open]")).not.toHaveCount(0);
  await rules.uncheck();
  await expect(baseline.getByRole("status")).toContainText("Rules excluded");
  await expect(baseline.locator("h3, dl, details")).toHaveCount(0);
  await expect(baseline).not.toContainText("TRACKTOTAL");
  await expect(baseline).not.toContainText("one Undo");
  await rules.check();
  await expect(details).toBeVisible();
  await expect(baseline).toContainText("TRACKTOTAL");
  await expect(baseline.locator("details[open]")).toHaveCount(0);
  await rules.uncheck();
  const dialog = page.getByTestId("normalization");
  const next = page.getByTestId("norm-next");
  await expect(page.getByTestId("norm-step-2")).toBeDisabled();
  await expect(page.getByTestId("norm-step-3")).toBeDisabled();
  await next.click(); // Identify
  await next.click(); // local confirmation -> Names
  await page.getByTestId("norm-local-continue").click();
  await expect(page.getByTestId("norm-step-2")).toBeDisabled();
  await next.click(); // Data & cover
  await expect(page.getByTestId("norm-step-3")).toBeDisabled();
  const date = dialog.getByRole("textbox", { name: /^DATE / });
  await date.fill("2025");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(open).toContainText("Resume normalization · 3/4");
  await expect(header).toContainText("Rules excluded");
  await open.click();
  await expect(date).toHaveValue("2025");
  await page.getByTestId("norm-prepare").click();
  await expect(rules).not.toBeChecked();
  await expect(details).toHaveCount(0);
  await page.getByTestId("norm-step-2").click();
  await next.click(); // Summary
  await expect(page.getByTestId("norm-rule-impact")).toBeVisible();
  await next.click();
  await page.getByTestId("norm-confirm-ok").click();
  const review = page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
  await page.getByTestId("norm-review-rules").click();
  expect((await review).postDataJSON()).toMatchObject({ album_ids: [id] });
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect((await getTracks()).tracks.map(t => t.tags.DATE)).toEqual(tracks.map(() => ["2025"]));
});

test("preparation stays local through save, then one Undo restores both the rules and manual DATE", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<AlbumTracks>("get", url + "/tracks")).tracks;
  await api.json("post", "/api/tracks/edit", {
    items: (await read()).map(t => ({track_id:t.id, ops:[{op:"remove",key:"DATE"},{op:"remove",key:"YEAR"}]})),
  });
  const before = (await read()).map(t => t.tags);
  const lookups: string[] = [];
  page.on("request", r => { if (/\/(online-fill|intl-titles|cover-search)\?/.test(r.url())) lookups.push(r.url()); });
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  const next = page.getByTestId("norm-next");
  await expect(page.getByTestId("norm-rule-baseline")).toContainText("TRACKTOTAL");
  await expect(page.getByTestId("norm-include-rules")).toBeChecked();
  await page.getByTestId("norm-rule-details").click();
  await page.getByTestId("norm-save").click();
  await expect(page.getByTestId("normalization")).toContainText("Draft saved");
  await page.reload();
  await expect(page.getByTestId("norm-include-rules")).toBeChecked();
  await next.click();
  await expect(page.getByTestId("norm-missing")).toContainText("DATE");
  await next.click();
  await page.getByTestId("norm-local-continue").click();
  await next.click();
  await page.getByRole("textbox",{name:/^DATE /}).fill("2025");
  await expect(page.getByTestId("normalization").getByRole("textbox",{name:/^TRACKTOTAL /})).toHaveCount(0);
  await next.click();
  await expect(page.getByTestId("norm-combined")).toBeVisible();
  expect((await read()).map(t => t.tags)).toEqual(before);
  await next.click();
  await page.getByTestId("norm-confirm-ok").click();
  const undo = page.getByRole("button",{name:"Undo changes"});
  await expect(undo).toBeVisible();
  const result = await read();
  for (const track of result) {
    expect(track.tags.DATE).toEqual(["2025"]);
    expect(track.tags.TRACKTOTAL).toEqual(["3"]);
  }
  await undo.click();
  await expect.poll(async () => (await read()).map(t => t.tags)).toEqual(before);
  expect(lookups).toEqual([]);
});

test("partial search keeps results and exposes only sanitized details on request", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.route("**/online-fill?**",async route=>{
    const response = await route.fetch();
    const data = await response.json();
    data.errors = [{source:"musicbrainz", error:"HTTP 503 internal diagnostic"}];
    await route.fulfill({response,json:data});
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  const alert = page.getByTestId("norm-provider-issues");
  await expect(alert).toContainText("Some catalogs did not respond");
  await expect(page.getByTestId("norm-candidate").first()).toBeVisible();
  await expect(alert.getByText(/503/)).toBeHidden();
  await alert.locator("summary").click();
  await expect(alert.getByText(/503/)).toBeVisible();
  await expect(alert).not.toContainText("internal diagnostic");
});

test("album menu previews the whole album with a selection and opens the same draft at a requested step", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const id = album!.id;
  await page.goto("/#/album/" + id);
  const options = page.getByTestId("album-guide-options");
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await options.press("ArrowDown");
  await expect(page.getByTestId("album-rules-only")).toBeFocused();
  const preview = page.waitForRequest(request => request.url().endsWith("/api/pipeline/preview"));
  await page.keyboard.press("Enter");
  const request = (await preview).postDataJSON();
  expect(request.album_ids).toEqual([id]);
  expect(request.track_ids).toBeUndefined();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("selection-count")).toBeVisible();

  await options.click();
  // No draft yet: no step shortcuts in the dropdown
  await expect(page.locator('[data-testid^="guide-step-"]')).toHaveCount(0);
  await page.keyboard.press("Escape");

  // Progress through Prepare -> Identify -> Names -> Data and cover, then save draft
  await page.getByTestId("normalize-album").click();
  const dialog = page.getByTestId("normalization");
  const next = page.getByTestId("norm-next");
  await expect(page.getByTestId("norm-include-rules")).toBeChecked();
  await next.click();
  await expect(dialog).toContainText("Rules included");
  await next.click();
  await next.click();
  const label = dialog.getByRole("row").filter({ hasText: "LABEL" }).first().locator("input.input");
  await label.fill("Independent Label");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();

  // With a draft saved at step 3 (Data and cover), steps 1..3 are enabled and step 4 (Summary) is locked!
  await options.click();
  await expect(page.locator('[data-testid^="guide-step-"]')).toHaveCount(4);
  await expect(page.getByTestId("guide-step-identity")).toBeEnabled();
  await expect(page.getByTestId("guide-step-names")).toBeEnabled();
  await expect(page.getByTestId("guide-step-fields")).toBeEnabled();
  await expect(page.getByTestId("guide-step-summary")).toBeDisabled();
  await page.getByTestId("guide-step-names").click();
  await expect(page.getByTestId("norm-step-1")).toHaveAttribute("aria-current", "step");
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Independent Label");
  await next.click();
  await expect(page.getByTestId("norm-matrix")).toContainText("Independent Label");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await expect(label).toHaveValue("Independent Label");
});

test("ready albums keep one export action and a compact accessible guide at 390px", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  await api.applyPipeline();
  const [album] = await api.albums();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/album/" + album!.id);
  const header = page.getByTestId("album-header");
  await expect(header.getByTestId("go-export")).toHaveClass(/btn-primary/);
  const guide = header.getByTestId("guided-summary");
  await expect(guide.getByTestId("normalize-album")).toHaveText("Riapri guida");
  await expect(guide.getByTestId("review-ok")).toHaveAttribute("data-status", "ready");
  expect(await guide.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.getByTestId("album-guide-options").press("ArrowDown");
  await expect(page.getByTestId("album-rules-only")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("album-guide-options")).toBeFocused();
  await expect(page.getByTestId("track-grid")).toBeVisible();
});

test("keeping release identifiers only affects the selected draft", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const id = album!.id;
  const { tracks } = await api.json<AlbumTracks>("get", `/api/albums/${id}/tracks`);
  const settings = "/api/settings/general";
  const getSchema = async () => (await api.json<{ tag_schema: { keep: string[] } }>("get", settings)).tag_schema;
  const original = await getSchema();
  try {
    await api.json("put", settings, { tag_schema: { ...original, keep: original.keep.filter(k => k !== "BARCODE") } });
    await api.json("post", "/api/tracks/edit", {
      items: tracks.map(track => ({ track_id: track.id, ops: [{ op: "set", key: "BARCODE", values: ["0196873722672"] }] })),
    });
    await page.goto("/#/album/" + id);
    await page.getByTestId("normalize-album").click();
    const warning = page.getByTestId("norm-rule-risk");
    await expect(warning).toContainText("BARCODE");
    await warning.getByRole("checkbox").check();
    await expect(page.getByTestId("norm-rule-baseline").locator("dl")).not.toContainText("BARCODE");
    await page.getByTestId("norm-save").click();
    await expect.poll(async () => (await api.json<{ draft?: { include_rules: string } }>("get", `/api/albums/${id}/normalization`)).draft?.include_rules).toBe("keep");
    expect((await getSchema()).keep).not.toContain("BARCODE");
  } finally {
    await api.json("put", settings, { tag_schema: original });
  }
});

test("matching barcodes with an invalid check digit are not labeled as conflicting", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<AlbumTracks>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map(track => ({ track_id: track.id,
      ops: ["BARCODE", "QOBUZ_ALBUM_UPC"].map(key => ({ op: "set", key, values: ["0060252785173"] })) })),
  });
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  const next = page.getByTestId("norm-next");
  await next.click();
  await next.click();
  await next.click();
  const row = page.getByTestId("normalization").getByRole("row").filter({ hasText: "QOBUZ_ALBUM_UPC" });
  await expect(row).toContainText("Invalid checksum");
  await expect(row).not.toContainText("Conflict");
  await expect(row.getByRole("checkbox")).toHaveCount(0);
});

test("the release flag offers an optional editable edition after cleanup", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<AlbumTracks>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map(track => ({ track_id: track.id,
      ops: [{ op: "set", key: "QOBUZ_ALBUM_RELEASE_TAGS", values: ["deluxe"] }] })),
  });
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  const next = page.getByTestId("norm-next");
  await next.click();
  await next.click();
  await next.click();
  const row = page.getByTestId("normalization").getByRole("row").filter({ hasText: "QOBUZ_ALBUM_RELEASE_TAGS" });
  await expect(row.getByRole("checkbox")).not.toBeChecked();
  const input = row.locator("input.input");
  await expect(input).toHaveValue("Deluxe Edition");
  await input.fill("Japanese Edition");
  await expect(page.getByTestId("normalization").getByRole("checkbox", { name: /EDITION/ })).toBeChecked();
});
