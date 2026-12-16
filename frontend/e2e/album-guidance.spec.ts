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
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-rules").click();
  await page.getByTestId("advanced-run").click();
  expect((await preview).postDataJSON()).toMatchObject({ album_ids: [id] });
  await page.keyboard.press("Escape");
  const open = header.getByTestId("normalize-album");
  await open.click();
  await page.getByTestId("norm-include-rules").uncheck();
  const dialog = page.getByTestId("normalization");
  await page.getByTestId("norm-step-2").click();
  const date = dialog.getByRole("textbox", { name: /^DATE / });
  await date.fill("2025");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(open).toContainText("Resume normalization · 3/6");
  await expect(header).toContainText("Rules excluded");
  await open.click();
  await expect(date).toHaveValue("2025");
  await page.getByTestId("norm-step-5").click();
  await expect(page.getByTestId("norm-rule-impact")).toBeVisible();
  await page.getByTestId("norm-next").click();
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
  await page.getByTestId("norm-step-2").click();
  await page.getByRole("textbox",{name:/^DATE /}).fill("2025");
  await page.getByTestId("norm-step-3").click();
  await expect(page.getByTestId("normalization").getByRole("textbox",{name:/^TRACKTOTAL /})).toHaveCount(0);
  await page.getByTestId("norm-step-5").click();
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
