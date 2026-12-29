import type { TrackView } from "../src/api/types";
import { expect, test } from "./fixtures";

test("compose work and movement on the DAP only and preview both destinations", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: TrackView[] }>("get", `/api/albums/${album!.id}/tracks`);
  const tags = { TITLE: "Cue", WORK: "Suite", MOVEMENTNUMBER: "II", MOVEMENT: "Adagio", GROUPING: "Score" };
  await api.json("post", "/api/tracks/edit", { items: [{
    track_id: tracks[0]!.id,
    ops: Object.entries(tags).map(([key, value]) => ({ op: "set", key, values: [value] })),
  }] });
  await page.goto("/#/settings?tab=export&section=profiles");
  for (const dest of ["flac", "mp3"]) {
    const advanced = page.getByTestId(`advanced-${dest}`);
    if (!(await advanced.evaluate(node => node.hasAttribute("open")))) await advanced.locator("summary").click();
    await expect(page.getByTestId(`work-title-${dest}`)).not.toBeChecked();
  }
  await page.getByTestId("work-title-mp3").check();
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await page.goto(`/#/export?only=${album!.id}`);
  await expect(page.getByTestId("start-export")).toBeEnabled();
  const rows = page.getByTestId("plan-destination-tags");
  const drawer = page.getByTestId("track-tags-drawer");
  for (const [file, title] of [["Cue.flac", "Cue"], ["Cue.mp3", "Suite: II. Adagio"]] as const) {
    await rows.and(page.getByRole("button", { name: file })).click();
    await expect(drawer.locator('[data-tag="TITLE" i] dd:not([data-before])')).toHaveText(title);
    await expect(drawer.locator('[data-tag="WORK" i] dd')).toHaveText("Suite");
    await expect(drawer.locator('[data-tag="GROUPING" i] dd')).toHaveText("Score");
    await expect(drawer.locator('[data-tag="MOVEMENTTOTAL" i]')).toHaveCount(0);
  }
});
