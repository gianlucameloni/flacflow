import { expect, test } from "./fixtures";

test("Latin edition spellings are previewed, opt-in and independent from original titles", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{tracks:{id:number;tags:Record<string,string[]>}[]}>("get",url+"/tracks")).tracks;
  const titles = ["tree,stone", "RiverSong", "AM2:00"];
  const spellings = ["Tree, Stone", "River Song", "AM 2:00"];
  await api.json("post", "/api/tracks/edit", {items: (await read()).slice(0, 3).map((track, i) => ({
    track_id: track.id, ops: [{op:"set", key:"TITLE", values:[titles[i]]}],
  }))});
  const before = await read();
  await page.route("**/intl-titles?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.fields = before.slice(0, 3).map((track, i) => {
      const current = track.tags.TITLE![0]!;
      return {
        tag: "TITLE", intl_tag: "TITLE_INTL", current, track_ids: [track.id], recommended: null, existing: null,
        candidates: [{ source: "musicbrainz", release: data.chosen, chosen: true, kind: "official",
          value: spellings[i], style_only: true, edition_style: true, confidence: "full" }],
      };
    });
    await route.fulfill({response, json: data});
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  const prep = page.getByTestId("norm-edition-preparation");
  await expect(prep.getByText("Edition spellings").locator("..")).toContainText("3");
  await expect(prep.getByText("Tracks with alternate titles").locator("..")).toContainText("0 of 6");
  await page.getByTestId("norm-edition-continue").click();
  await page.getByTestId("norm-step-3").click();
  const dialog = page.getByTestId("normalization");
  const rows = dialog.getByRole("row").filter({hasText:"Style only"});
  await expect(rows).toHaveCount(3);
  const first = rows.first().getByRole("checkbox");
  await expect(first).not.toBeChecked();
  for (const [index, title] of spellings.entries()) {
    await expect(rows.nth(index).getByRole("textbox")).toHaveValue(title);
  }
  await first.check();
  await first.uncheck();
  await dialog.getByRole("button",{name:"Use edition spelling (2)"}).click();
  await expect(first).not.toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  await page.getByTestId("norm-step-2").click();
  await page.getByTestId("norm-step-3").click();
  await expect(first).not.toBeChecked();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  const undo = page.getByTestId("norm-section-undo");
  const clear = page.getByTestId("norm-section-clear");
  await page.getByTestId("norm-step-2").click();
  const label = dialog.getByRole("row").filter({hasText: "LABEL"}).first().locator("input.input");
  await label.fill("Independent Label");
  await page.getByTestId("norm-step-3").click();
  await undo.click();
  await expect(rows.nth(1).getByRole("checkbox")).not.toBeChecked();
  await dialog.getByRole("button",{name:"Use edition spelling (2)"}).click();
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Independent Label");
  await clear.click();
  await expect(label).toHaveValue("Aurora Records");
  await undo.click();
  await expect(label).toHaveValue("Independent Label");
  await page.getByTestId("norm-step-3").click();
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", {name: "Close", exact: true}).click();
  await page.getByTestId("normalize-album").click();
  await expect(undo).toBeDisabled();
  await page.getByTestId("norm-uncheck-intl").click();
  await expect(rows.nth(1).getByRole("checkbox")).not.toBeChecked();
  await undo.click();
  await expect(rows.nth(1).getByRole("checkbox")).toBeChecked();
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Independent Label");
  expect(await read()).toEqual(before);
});
