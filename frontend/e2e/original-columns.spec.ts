import type { ExportProfile, TrackView } from "../src/api/types";
import { expect, test } from "./fixtures";

test("the grid shows read-only original backups for the selected export profile", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const { tracks } = await api.json<{tracks: TrackView[]}>("get", `/api/albums/${album!.id}/tracks`);
  const id = tracks[0]!.id;
  await api.json("post", "/api/tracks/edit", {items: [{track_id:id, ops:[
    {op:"set", key:"TITLE", values:["風"]}, {op:"set", key:"TITLE_INTL", values:["Wind"]},
  ]}]});
  const [p] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  const url = `/api/export-profiles/${p!.id}`;
  try {
    await api.json("put", url, {...p, flac:{...p!.flac, enabled:true, intl_titles:"intl_keep"}});
    await page.goto(`/#/album/${album!.id}`);
    const head = page.locator('[data-col-head="preview:TITLE_ORIGINAL"]');
    await expect(head).toContainText("TITLE_ORIGINAL");
    await expect(head.getByTestId("edit-mark")).toHaveCount(0);
    await expect(page.locator(`[data-cell="${id}:preview:TITLE_ORIGINAL"]`)).toHaveText("風");
    await api.json("put", url, p);
    await page.reload();
    await expect(page.locator('[data-col-head="tag:TITLE_INTL"]')).toBeVisible();
    await expect(head).toHaveCount(0);
  } finally {
    await api.json("put", url, p);
  }
});
