import { expect, test } from "./fixtures";
import type { AlbumTracks } from "../src/api/types";

for (const tag of ["ARTIST", "ALBUMARTIST"] as const) test(`${tag} boundaries use the selected edition while the original stays intact`, async ({ api, page }) => {
  const local = "Julianna Barwick";
  const edition = "Julianna Barwick & Mary Lattimore";
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<AlbumTracks>("get", url + "/tracks")).tracks;
  const tracks = await read();
  await api.json("post", "/api/tracks/edit", { items: tracks.map(track => ({
    track_id: track.id, ops: [
      { op: "set", key: tag, values: [local] },
      { op: "set", key: tag === "ARTIST" ? "ALBUMARTIST" : "ARTIST", values: [local + ", Mary Lattimore"] },
    ],
  })) });
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.route("**/online-fill?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    if (new URL(route.request().url()).searchParams.has("selected_only")) {
      data.fields = [];
      data.differs = [{ source: "itunes", release: data.chosen, tag, current: [local],
        track_ids: tracks.map(t => t.id), severity: "info", value: edition, ticked: true, name_class: "review" }];
    }
    await route.fulfill({ response, json: data });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const id = (name: string) => page.getByTestId("norm-" + name);
  await id("include-rules").uncheck();
  await id("next").click();
  await id("lookup").click();
  await id("candidate").first().click();
  await id("next").click();
  await id("edition-continue").click();
  const row = page.locator('[data-original="Julianna Barwick"]');
  const source = row.locator("select").first();
  const before = await read();
  await source.selectOption(edition);
  await row.getByTestId("credit-edit").click();
  await expect(row.getByTestId("credit-mark")).toHaveText("&");
  await row.getByTestId("credit-cancel").click();
  await source.selectOption(local);
  await row.getByTestId("credit-edit").click();
  await expect(row.getByTestId("credit-composition")).toHaveText(local);
  await row.getByTestId("credit-cancel").click();
  await source.selectOption(edition);
  await row.getByTestId("credit-edit").click();
  await row.getByTestId("credit-manual").click();
  await expect(row.getByTestId("credit-name").nth(1)).toHaveValue("Mary Lattimore");
  await row.getByTestId("credit-boundaries").click();
  await row.getByTestId("credit-separator").check();
  await row.getByLabel("Separator", { exact: true }).fill("&");
  await expect(row.getByTestId("credit-composition")).toHaveText(edition, { timeout: 1500 });
  await expect(row.getByTestId("credit-confirm")).toBeEnabled();
  await row.getByTestId("credit-confirm").click();
  const dialog = page.getByTestId("normalization");
  await id("save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("normalize-album").click();
  await row.getByTestId("credit-edit").click();
  await expect(row.getByTestId("credit-name").nth(1)).toHaveValue("Mary Lattimore");
  await row.getByTestId("credit-confirm").click();
  expect((await read()).map(t => t.tags)).toEqual(before.map(t => t.tags));
  await id("next").click();
  await id("next").click();
  await expect(id("matrix")).toBeVisible();
  await id("next").click();
  await id("confirm-ok").click();
  const undo = dialog.getByRole("button", { name: "Undo changes" });
  await expect(undo).toBeVisible();
  for (const track of await read()) {
    expect(track.tags[tag]).toEqual([edition]);
    expect(track.tags[tag + "S"]).toEqual([local, "Mary Lattimore"]);
  }
  await undo.click();
  await expect.poll(async () => (await read()).map(t => t.tags)).toEqual(before.map(t => t.tags));
});
