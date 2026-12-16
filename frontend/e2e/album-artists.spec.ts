import { type Api, expect, test } from "./fixtures";
import type { AlbumTracks } from "../src/api/types";

async function sample(api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = `/api/albums/${album!.id}/tracks`;
  const tracks = () => api.json<AlbumTracks>("get", url).then((response) => response.tracks);
  return { id: album!.id, tracks };
}

test("album artist decisions stay local until the combined review is applied and reverse together", async ({api, page}) => {
  const { id, tracks } = await sample(api);
  const albumName = "RADWIMPS, 陣内一真";
  const reversed = "陣内一真, RADWIMPS";
  await api.json("post", "/api/tracks/edit", {items: (await tracks()).map((track, i) => ({
    track_id: track.id, ops: [
      { op: "set", key: "ALBUMARTIST", values: [albumName] },
      { op: "set", key: "ARTIST", values: [i === 1 ? reversed : albumName] },
    ],
  }))});
  const before = (await tracks()).map((track) => track.tags);
  const requests: string[] = [];
  page.on("request", (req) => {
    if (/\/(online-fill|intl-titles|cover-search)[?]/.test(req.url())) requests.push(req.url());
  });
  await page.goto(`/#/album/${id}`);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-direct").click();
  await page.getByTestId("album-artists-menu").click();
  const artists = page.getByTestId("album-artists");
  await expect(artists.getByTestId("album-credit")).toHaveCount(2);
  for (const original of [albumName, reversed]) {
    const group = artists.locator(`[data-original="${original}"]`);
    await group.getByTestId("credit-edit").click();
    await expect(page.getByTestId("review-apply")).toBeDisabled();
    await expect(group.getByTestId("credit-mark")).toHaveAttribute("aria-pressed", "true");
    await group.getByTestId("credit-confirm").click();
  }
  await expect(artists.getByTestId("credit-variant")).toHaveCount(1);
  await artists.getByTestId("credit-variant").fill("Kazuma Jinnouchi");
  await expect(artists.getByTestId("credit-composed")).toContainText("RADWIMPS, Kazuma Jinnouchi");
  await expect(artists.getByTestId("credit-composed")).toContainText("Kazuma Jinnouchi, RADWIMPS");
  const preview = page.getByTestId("metadata-preview");
  await preview.locator("summary").first().click();
  await expect(preview).toContainText("Kazuma Jinnouchi, RADWIMPS");
  await page.getByTestId("review-apply").click();
  expect((await tracks()).map((track) => track.tags)).toEqual(before);
  await page.getByTestId("review-confirm").click();
  await expect(artists).toBeHidden();
  const after = (await tracks()).map((track) => track.tags);
  expect(after[1]?.ARTIST_INTL).toEqual(["Kazuma Jinnouchi, RADWIMPS"]);
  expect(after[1]?.ALBUMARTIST_INTL).toEqual(["RADWIMPS, Kazuma Jinnouchi"]);
  expect(after[1]?.ARTISTS).toEqual(["陣内一真", "RADWIMPS"]);
  await api.json("post", "/api/workspace/undo");
  expect((await tracks()).map((track) => track.tags)).toEqual(before);
  await api.json("post", "/api/workspace/redo");
  expect((await tracks()).map((track) => track.tags)).toEqual(after);
  expect(requests).toEqual([]);
});

test("boundaries, manual correction and track exceptions never rewrite excluded credits", async ({api, page}) => {
  const { id, tracks } = await sample(api);
  const raw = "Earth, Wind & Fire, Stevie Wonder";
  const malformed = "Earth, Wind & Fire,";
  await api.json("post", "/api/tracks/edit", {items: (await tracks()).slice(0,3).map((track, i) => ({
    track_id: track.id, ops: [{ op:"set", key:"ARTIST", values:[i === 2 ? malformed : raw] }],
  }))});
  await page.setViewportSize({width:390,height:844});
  await page.goto(`/#/album/${id}?review=artists`);
  const group = page.locator(`[data-original="${raw}"]`).first();
  await group.getByTestId("credit-edit").click();
  await group.getByTestId("credit-mark").nth(0).click();
  await group.getByTestId("credit-mark").nth(1).click();
  await group.locator("summary").click();
  await group.getByTestId("credit-scope").last().uncheck();
  await group.getByTestId("credit-confirm").click();
  const correction = page.locator(`[data-original="${malformed}"]`).first();
  await correction.getByTestId("credit-edit").click();
  await correction.getByTestId("credit-separator").click();
  await correction.getByTestId("credit-boundaries").click();
  await correction.getByTestId("credit-mark").first().click();
  await correction.getByTestId("credit-mark").nth(1).click();
  await correction.getByTestId("credit-manual").click();
  await correction.getByTestId("credit-name").fill("Earth, Wind & Fire");
  await correction.getByTestId("credit-confirm").click();
  await page.getByTestId("review-apply").click();
  await page.getByTestId("review-confirm").click();
  await expect(page.getByTestId("review-panel")).toBeHidden();
  const after = await tracks();
  expect(after[0]?.tags.ARTISTS).toEqual(["Earth, Wind & Fire", "Stevie Wonder"]);
  expect(after[1]?.tags.ARTIST).toEqual([raw]);
  expect(after[1]?.tags.ARTISTS).toBeUndefined();
  expect(after[2]?.tags.ARTIST).toEqual(["Earth, Wind & Fire"]);
});
