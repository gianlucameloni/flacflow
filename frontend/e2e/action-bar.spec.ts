import { expect, test } from "./fixtures";

test("toolbar and flow buttons: same menus in the album view, the tracks view and the album page; scope = selection, else everything", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  // one album has run the rules, the others are still pending: the old default (pending only) would skip it
  const first = albums[0]!.id;
  const plan = await api.json<{ token: string }>("post", "/api/pipeline/preview", { album_ids: [first] });
  await api.json("post", "/api/pipeline/apply", { album_ids: [first], token: plan.token });

  // album view: the flow buttons sit at page level, next to the view switcher
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  const bar = page.getByTestId("action-bar");
  await expect(bar).toBeVisible();
  for (const id of ["more-button"]) await expect(bar.getByTestId(id)).toBeVisible();
  for (const id of ["workspace-guide-next", "go-export"]) {
    await expect(page.getByTestId(id)).toBeVisible();
    await expect(bar.getByTestId(id)).toHaveCount(0);
  }
  const trigger = page.getByTestId("workspace-guide-menu");
  await trigger.press("ArrowDown");
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await trigger.click();
  await expect(page.getByTestId("pipeline-pending")).toBeVisible();
  await expect(page.getByTestId("run-pipeline")).toContainText(/regole/i);
  // nothing selected: no "0 selected / Deselect"
  await expect(page.getByTestId("selection-count")).toHaveCount(0);
  await expect(page.getByTestId("deselect")).toHaveCount(0);

  // nothing selected: the rules cover every album, not only the pending ones
  const previewReq = page.waitForRequest((r) => r.url().includes("/api/pipeline/preview") && r.method() === "POST");
  await page.getByTestId("run-pipeline").click();
  const body = (await previewReq).postDataJSON() as { album_ids?: number[] };
  expect([...(body.album_ids ?? [])].sort((a, b) => a - b)).toEqual(albums.map((a) => a.id).sort((a, b) => a - b));
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);

  // "Cerca i testi…" is reachable from Advanced tools (and there is no separate button)
  await expect(page.getByTestId("lyrics-button")).toHaveCount(0);
  await bar.getByTestId("more-button").click();
  await page.getByRole("menuitem", { name: "Cerca i testi…" }).click();
  await expect(page.getByTestId("lyrics-dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);

  // selecting an album turns the left part of the same row into the selection bar
  await page.locator(`tr[data-album-id="${first}"]`).getByRole("checkbox").check();
  await expect(bar.getByTestId("selection-count")).toHaveText("1 album selezionato");
  await expect(bar.getByTestId("selection-rules")).toContainText("Applica regole a 1");
  await bar.getByTestId("deselect").click();
  await expect(page.getByTestId("selection-count")).toHaveCount(0);

  // tracks view: same toolbar, the flow buttons in the same place
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  const tracksBar = page.locator("[role=tabpanel]:visible").getByTestId("action-bar");
  for (const id of ["more-button", "columns-button", "group-button"]) await expect(tracksBar.getByTestId(id)).toBeVisible();
  await expect(page.getByTestId("go-export")).toBeVisible();
  await expect(page.getByTestId("run-pipeline")).toBeVisible();
  await expect(page.getByTestId("view-button")).toHaveCount(0);

  // album page: the flow buttons are in the album card
  await page.goto(`/#/album/${first}`);
  const albumBar = page.getByTestId("action-bar");
  await expect(albumBar).toBeVisible();
  await expect(page.getByTestId("more-button")).toBeVisible();
  for (const id of ["columns-button", "panel-toggle"]) await expect(albumBar.getByTestId(id)).toBeVisible();
  await expect(albumBar.getByTestId("group-button")).toHaveCount(0);
  await expect(page.getByTestId("run-pipeline")).toHaveCount(0);
  await expect(page.getByTestId("normalize-album")).toBeVisible();
  await expect(page.getByTestId("go-export")).toBeVisible();
});

test("album page: Go to export has no library count and opens the Export page with that album alone selected", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  const mine = albums[1]!.id;
  await page.goto(`/#/album/${mine}`);
  const go = page.getByTestId("go-export");
  await expect(go).toBeVisible();
  await expect(go).not.toContainText("pronti"); // no «N pronti» of the whole library
  await go.click();
  await expect(page).toHaveURL(new RegExp(`/export\\?.*only=(%22)?${mine}`));
  const rows = page.getByTestId("export-album-row");
  await expect(rows).toHaveCount(albums.length);
  await expect(rows.locator("input[type=checkbox]:checked")).toHaveCount(1);
});

test("global Go to export selects only the albums that are really ready (rules applied, nothing blocking)", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  const first = albums[0]!.id;
  const plan = await api.json<{ token: string }>("post", "/api/pipeline/preview", { album_ids: [first] });
  await api.json("post", "/api/pipeline/apply", { album_ids: [first], token: plan.token });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  await page.getByTestId("go-export").click();
  await expect(page).toHaveURL(/\/export/);
  const rows = page.getByTestId("export-album-row");
  await expect(rows).toHaveCount(albums.length);
  // only the album whose rules were applied (and that nothing blocks) is selected
  await expect(rows.locator("input[type=checkbox]:checked")).toHaveCount(1);
});

test("Review surfaces the same remaining gaps as the album guide before applying rules", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map(track => ({ track_id: track.id, ops: [{ op: "remove", key: "DATE" }, { op: "remove", key: "YEAR" }] })),
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: /^Revisione/ }).click();
  const gaps = page.getByTestId("preparation-gaps");
  await expect(gaps).toContainText("DATE");
  await expect(gaps).not.toContainText("TRACKTOTAL");
  await gaps.getByTestId("review-normalize-album").click();
  await expect(page.getByTestId("norm-rule-baseline")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/album/${album!.id}\\?.*review=normalize`));
});
