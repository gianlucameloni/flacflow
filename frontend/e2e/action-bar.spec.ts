import { expect, test } from "./fixtures";

const BAR_BUTTONS = ["tools-button", "controls-button", "run-pipeline", "go-export"] as const;

test("action bar: same buttons in the album view, the tracks view and the album page; scope = selection, else everything", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  // one album has run the pipeline, the others are still pending: the old default (pending only) would skip it
  const first = albums[0]!.id;
  const plan = await api.json<{ token: string }>("post", "/api/pipeline/preview", { album_ids: [first] });
  await api.json("post", "/api/pipeline/apply", { album_ids: [first], token: plan.token });

  // album view
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  const bar = page.getByTestId("action-bar");
  await expect(bar).toBeVisible();
  for (const id of BAR_BUTTONS) await expect(bar.getByTestId(id)).toBeVisible();
  await expect(bar.getByTestId("pipeline-pending")).toBeVisible();
  await expect(bar.getByTestId("run-pipeline")).toContainText("Esegui pipeline");

  // nothing selected: the pipeline covers every album, not only the pending ones
  const previewReq = page.waitForRequest((r) => r.url().includes("/api/pipeline/preview") && r.method() === "POST");
  await bar.getByTestId("run-pipeline").click();
  const body = (await previewReq).postDataJSON() as { album_ids?: number[] };
  expect([...(body.album_ids ?? [])].sort((a, b) => a - b)).toEqual(albums.map((a) => a.id).sort((a, b) => a - b));
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);

  // "Cerca i testi…" is reachable from Actions in the album view (and there is no separate button any more)
  await expect(page.getByTestId("lyrics-button")).toHaveCount(0);
  await bar.getByTestId("tools-button").click();
  await page.getByRole("menuitem", { name: "Cerca i testi…" }).click();
  await expect(page.getByTestId("lyrics-dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);

  // tracks view: same bar, including "Vai all'export"
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  const tracksBar = page.locator("[role=tabpanel]:visible").getByTestId("action-bar");
  for (const id of BAR_BUTTONS) await expect(tracksBar.getByTestId(id)).toBeVisible();
  await expect(tracksBar.getByTestId("go-export")).toBeVisible();
  // the grid keeps its own row: filters, columns
  await expect(page.getByTestId("columns-button")).toBeVisible();

  // album page
  await page.goto(`/#/album/${first}`);
  const albumBar = page.getByTestId("action-bar");
  await expect(albumBar).toBeVisible();
  for (const id of BAR_BUTTONS) await expect(albumBar.getByTestId(id)).toBeVisible();
});
