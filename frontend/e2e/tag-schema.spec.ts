import { expect, test } from "./fixtures";

test("Settings › Albums and tags › Tags: add, move and remove tags of the schema, then save", async ({ page, api }) => {
  const original = (await api.json<{ tag_schema: unknown }>("get", "/api/settings/general")).tag_schema;
  try {
    await schemaFlow(page, api);
  } finally {
    await api.json("put", "/api/settings/general", { tag_schema: original }); // the settings outlive the test
  }
});

async function schemaFlow(page: import("@playwright/test").Page, api: import("./fixtures").Api) {
  await page.goto("/#/settings?tab=albums&section=tags");
  const card = page.getByTestId("tag-schema-settings");
  await expect(card.locator("[data-testid=schema-required-list] [data-key=TITLE]")).toHaveCount(1);
  await expect(card.locator("[data-testid=schema-recommended-list] [data-key=GENRE]")).toHaveCount(1);
  await expect(card.getByTestId("schema-managed")).toContainText("TITLE_INTL");

  // a new recommended tag, GENRE becomes required, LABEL leaves the schema
  await card.getByTestId("schema-recommended-input").fill("mood");
  await card.getByTestId("schema-recommended-add").click();
  await card.locator("[data-testid=schema-recommended-list] [data-key=GENRE]").getByTestId("schema-move").click();
  await card.locator("[data-testid=schema-recommended-list] [data-key=LABEL]").getByTestId("schema-remove").click();
  await page.getByTestId("unsaved-save").click();
  await expect
    .poll(async () => (await api.json<{ tag_schema: { required: string[]; recommended: string[]; album: string[] } }>("get", "/api/settings/general")).tag_schema)
    .toEqual({
      required: ["ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "DISCNUMBER", "DISCTOTAL", "TITLE", "TRACKNUMBER", "TRACKTOTAL", "GENRE"],
      recommended: ["ORIGINALDATE", "MOOD"],
      // LABEL left the schema, so it is not album-wide any more; the others keep their place
      album: ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "COMPILATION"],
    });

  // the scope toggle: MOOD becomes album-wide (last), then not any more
  const mood = card.locator("[data-testid=schema-recommended-list] [data-key=MOOD]").getByTestId("schema-album-toggle");
  await mood.check();
  await expect(card.locator("[data-testid=album-field-item]").last()).toHaveAttribute("data-key", "MOOD");
  await mood.uncheck();
  await expect(card.locator("[data-testid=album-field-item][data-key=MOOD]")).toHaveCount(0);
}

test("the Common rules follow the schema: a recommended tag missing is a note in the To review strip", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("details-toggle").click(); // notes are listed in Album info, never counted in the strip
  await expect(page.getByTestId("album-details")).toContainText("Tag consigliato mancante: GENRE");
});
