import type { EncoderProfile, ExportProfile, TrackView } from "../src/api/types";
import { expect, test } from "./fixtures";

for (const mode of ["credit_list", "primary_list"]) test(`FLAC ${mode} and single-field list in MP3 ID3v2.3`, async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: TrackView[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", { items: [{
    track_id: tracks[0]!.id,
    ops: [
      { op: "set", key: "TITLE", values: ["Artist pair"] },
      { op: "set", key: "ARTIST", values: ["AC/DC", "RADWIMPS"] },
    ],
  }] });
  const [profile] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  const [encoder] = await api.json<EncoderProfile[]>("get", "/api/encoder-profiles");
  const settings = `/api/export-profiles/${profile!.id}`;
  const encoderUrl = `/api/encoder-profiles/${encoder!.id}`;
  try {
    await api.json("put", encoderUrl, { ...encoder, id3_version: "2.3" });
    await api.json("put", settings, {
      ...profile,
      flac: { ...profile!.flac, enabled: true, artist_mode: "credit_only" },
      mp3: { ...profile!.mp3, enabled: true, artist_mode: "credit_list", artist_separator: "", encoder_profile_id: encoder!.id },
    });
    await page.goto("/#/settings?tab=export&section=profiles");
    for (const dest of ["flac", "mp3"]) {
      const advanced = page.getByTestId(`advanced-${dest}`);
      if (!(await advanced.evaluate((node) => node.hasAttribute("open")))) await advanced.locator("summary").click();
    }
    const flac = page.getByTestId("artist-output-flac");
    const mp3 = page.getByTestId("artist-output-mp3");
    await expect(flac.getByRole("combobox")).toHaveValue("credit_only");
    await flac.getByRole("combobox").selectOption(mode);
    await expect(mp3.locator('option[value="primary_list"]')).toBeDisabled();
    await expect(flac.getByRole("textbox")).toHaveCount(0);
    await expect(mp3.getByRole("textbox")).toHaveValue("");
    await mp3.getByRole("textbox").fill("; ");
    await expect(mp3).toContainText("Kazuma Jinnouchi; RADWIMPS");
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.goto(`/#/export?only=${album!.id}`);
    await expect(page.getByTestId("start-export")).toBeEnabled();
    await page.getByTestId("plan-rows").locator("summary").click();
    const rows = page.getByTestId("plan-table").getByTestId("plan-destination-tags");
    const drawer = page.getByTestId("track-tags-drawer");
    const artists = drawer.locator('[data-tag="ARTISTS" i] dd');
    await rows.filter({ hasText: /Artist pair\.flac$/ }).click();
    const main = drawer.locator('[data-tag="ARTIST" i] dd');
    if (mode === "primary_list") {
      await expect(main).toHaveText(["AC/DC", "RADWIMPS"]);
      await expect(artists).toHaveCount(0);
    } else {
      await expect(main).toHaveText("AC/DC, RADWIMPS");
      await expect(artists).toHaveText(["AC/DC", "RADWIMPS"]);
    }
    await rows.filter({ hasText: /Artist pair\.mp3$/ }).click();
    await expect(drawer.getByTestId("artist-output-summary")).toContainText("ID3v2.3");
    await expect(artists).toHaveText(["AC/DC; RADWIMPS"]);
  } finally {
    await api.json("put", settings, profile);
    await api.json("put", encoderUrl, encoder);
  }
});

test("Workspace explains artist lists per destination and keeps preview headers clean", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: TrackView[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", { items: tracks.map(track => ({
    track_id: track.id,
    ops: ["ARTISTS", "ALBUMARTISTS"].map(key => ({ op: "set", key, values: ["Alice", "Bob"] })),
  })) });
  const [profile] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  const url = `/api/export-profiles/${profile!.id}`;
  try {
    await api.json("put", url, {
      ...profile,
      flac: { ...profile!.flac, enabled: true, artist_mode: "primary_list" },
      mp3: { ...profile!.mp3, enabled: true, artist_mode: "credit_list" },
    });
    await page.goto(`/#/album/${album!.id}?review=normalize`);
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-next").click();
    await page.getByTestId("norm-next").click();
    const matrix = page.getByTestId("norm-matrix");
    for (const tag of ["ALBUMARTISTS", "ARTISTS"]) {
      const info = matrix.locator(`[data-export-hint="${tag}"]`);
      await info.focus();
      const tip = matrix.getByRole("tooltip");
      await expect(tip).toContainText("Used in " + tag.slice(0, -1));
      await expect(tip).toContainText("Kept");
      await info.press("Escape");
      await expect(tip).toHaveCount(0);
      await info.click();
      await expect(tip).toBeVisible();
      await info.press("Escape");
    }
    await matrix.getByRole("button", { name: /FLAC/ }).first().click();
    await expect(matrix.locator("[data-export-hint]")).toHaveCount(0);
    await expect(matrix.getByText("ARTISTS", { exact: true })).toHaveCount(0);
  } finally {
    await api.json("put", url, profile);
  }
});
