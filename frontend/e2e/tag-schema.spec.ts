import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

test("Settings › Albums and tags › Tags: add, move and remove tags of the schema, then save", async ({ page, api }) => {
  const original = (await api.json<{ tag_schema: { keep: string[] } }>("get", "/api/settings/general")).tag_schema;
  try {
    await schemaFlow(page, api, original.keep);
  } finally {
    await api.json("put", "/api/settings/general", { tag_schema: original }); // the settings outlive the test
  }
});

async function schemaFlow(page: import("@playwright/test").Page, api: import("./fixtures").Api, keep: string[]) {
  await page.goto("/#/settings?tab=albums&section=tags");
  const card = page.getByTestId("tag-schema-settings");
  await expect(card.locator("[data-testid=schema-required-list] [data-key=TITLE]")).toHaveCount(1);
  await expect(card.locator("[data-testid=schema-recommended-list] [data-key=GENRE]")).toHaveCount(1);
  await expect(card.getByTestId("schema-managed")).toContainText("TITLE_INTL");
  await expect(card.getByTestId("schema-managed")).toContainText(/Dipende dal profilo|Depends on export profile/);

  // a new recommended tag, GENRE becomes required, LABEL leaves the schema
  await card.getByTestId("schema-recommended-input").fill("mood");
  await card.getByTestId("schema-recommended-add").click();
  await card.locator("[data-testid=schema-recommended-list] [data-key=GENRE]").getByTestId("schema-move").click();
  await card.locator("[data-testid=schema-recommended-list] [data-key=LABEL]").getByTestId("schema-remove").click();
  await page.getByTestId("unsaved-save").click();
  await expect
    .poll(async () => (await api.json<{ tag_schema: { required: string[]; recommended: string[]; album: string[]; keep: string[] } }>("get", "/api/settings/general")).tag_schema)
    .toEqual({
      required: ["ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "DISCNUMBER", "DISCTOTAL", "TITLE", "TRACKNUMBER", "TRACKTOTAL", "GENRE"],
      recommended: ["ORIGINALDATE", "MOOD"],
      // LABEL left the schema, so it is not album-wide any more; the others keep their place
      album: ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "COMPILATION"],
      keep,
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

test("Common rules: a rule that follows the tag schema shows the effective list, not its own", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=rules");
  const card = page.getByTestId("rule-card").filter({ hasText: "Tieni solo questi tag" }).first();
  await expect(card.getByTestId("rule-schema-summary")).toContainText("Segue lo schema dei tag");
  await card.getByRole("button", { name: /Tieni solo questi tag/, expanded: false }).first().click();
  const eff = card.getByTestId("schema-effective");
  await expect(eff).toBeVisible();
  await expect(eff.getByTestId("schema-effective-recommended").getByText("LABEL", { exact: true })).toBeVisible();
  await expect(eff.getByTestId("schema-effective-managed")).toContainText("TITLE_INTL");
  await expect(eff.getByTestId("schema-effective-managed")).toContainText(/Dipende dal profilo|Depends on export profile/);
  await expect(eff.getByTestId("schema-effective-note")).toContainText("_INTL");
  await expect(card.getByLabel("Valore 1")).toHaveCount(0); // no editable list
  await expect(card.getByTestId("schema-effective-edit")).toBeVisible();

  // off: the manual list comes back and the summary goes
  await card.getByRole("checkbox", { name: "Usa lo schema dei tag" }).uncheck();
  await expect(card.getByTestId("schema-effective")).toHaveCount(0);
  await expect(card.getByLabel("Valore 1").first()).toBeVisible();
  // prefilled with the effective list of that moment (schema + managed), not the stale one: LABEL and TITLE_INTL are in
  const values = await card.locator("input[aria-label^=Valore]").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
  expect(values).toEqual(expect.arrayContaining(["LABEL", "TITLE", "TITLE_INTL"]));
  await expect(card.getByTestId("rule-schema-summary")).toHaveCount(0);
});

test("Common rules: the consistency rule follows the schema's album-wide tags, read-only, and prefills when switched off", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=rules");
  const card = page.getByTestId("rule-card").filter({ hasText: "Controlla coerenza dell'album" }).first();
  await expect(card.getByTestId("rule-schema-summary")).toContainText("tag di album");
  await card.getByRole("button", { name: /Controlla coerenza dell'album/, expanded: false }).first().click();
  const eff = card.getByTestId("schema-effective");
  await expect(eff).toBeVisible();
  await expect(eff.getByTestId("schema-effective-album").getByText("ORIGINALDATE", { exact: true })).toBeVisible();
  await expect(eff.getByTestId("schema-effective-edit")).toBeVisible();
  // off: the manual list comes back prefilled with the album-wide tags of that moment
  await card.getByRole("checkbox", { name: "Usa lo schema dei tag" }).uncheck();
  await expect(card.getByTestId("schema-effective")).toHaveCount(0);
  const values = await card.locator("input[aria-label^=Valore]").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
  expect(values).toEqual(expect.arrayContaining(["ALBUM", "ORIGINALDATE"]));
});

test("Keep level: a tag kept when present is preserved by the whitelist and never reported missing", async ({ page, api }) => {
  const original = (await api.json<{ tag_schema: { keep: string[] } }>("get", "/api/settings/general")).tag_schema;
  try {
    await page.goto("/#/settings?tab=albums&section=tags");
    const card = page.getByTestId("tag-schema-settings");
    await card.locator("[data-testid=schema-keep-list] [data-key=ISRC]").getByTestId("schema-remove").click();
    await card.locator("summary").filter({ hasText: /pubblicazione|publication/ }).click();
    await card.getByTestId("keep-publication").click();
    await card.getByTestId("keep-groups").locator(":scope > summary").click();
    await card.getByTestId("keep-group-technical").click();
    await expect(card.getByTestId("keep-group-technical")).toBeDisabled();
    await expect(card.locator("[data-testid=schema-keep-list] [data-key=MASTERINGENGINEER]")).toHaveCount(1);
    await card.getByTestId("schema-keep-input").fill("customid");
    await card.getByTestId("schema-keep-add").click();
    await expect(card.locator("[data-testid=schema-keep-list] [data-key=ISRC]")).toHaveCount(1);
    // LABEL (recommended, not album-wide) can be turned into «only keep»; the album-wide ones cannot
    await expect(card.locator("[data-testid=schema-recommended-list] [data-key=GENRE]").getByTestId("schema-to-keep")).toHaveCount(0);
    await card.locator("[data-testid=schema-recommended-list] [data-key=LABEL]").getByTestId("schema-album-toggle").uncheck();
    await card.locator("[data-testid=schema-recommended-list] [data-key=LABEL]").getByTestId("schema-to-keep").click();
    await expect(card.locator("[data-testid=schema-keep-list] [data-key=LABEL]")).toHaveCount(1);
    await page.getByTestId("unsaved-save").click();
    await expect
      .poll(async () => (await api.json<{ tag_schema: { keep: string[]; recommended: string[] } }>("get", "/api/settings/general")).tag_schema)
      .toMatchObject({ keep: expect.arrayContaining(["ISRC", "CUSTOMID", "LABEL"]) });
    const schema = (await api.json<{ tag_schema: { recommended: string[] } }>("get", "/api/settings/general")).tag_schema;
    expect(schema.recommended).not.toContain("LABEL");
    // the whitelist rule lists them as kept, without making them recommended
    await page.goto("/#/settings?tab=albums&section=rules");
    const rule = page.getByTestId("rule-card").filter({ hasText: "Tieni solo questi tag" }).first();
    await rule.getByRole("button", { name: /Tieni solo questi tag/, expanded: false }).first().click();
    await expect(rule.getByTestId("schema-effective-keep")).toContainText("ISRC");
    await expect(rule.getByTestId("schema-effective-keep")).toContainText("LABEL");
  } finally {
    await api.json("put", "/api/settings/general", { tag_schema: original });
  }
});

test("schema controls stay aligned with and without the keep action", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=tags");
  const required = page.getByTestId("schema-required");
  await expect(required).toBeVisible();
  const aligned = async () => {
    for (const id of ["schema-album-toggle", "schema-move", "schema-remove"]) {
      const positions = await required.getByTestId(id).evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x));
      expect(positions.length).toBeGreaterThan(1);
      expect(new Set(positions).size).toBe(1);
    }
  };
  await aligned();
  await checkMobileThemes(page, aligned);
});

test("additional edition labels survive a settings reload", async ({ page, api }) => {
  const url = "/api/settings/general";
  const original = (await api.json<{ edition_suffixes: string[] }>("get", url)).edition_suffixes;
  try {
    await page.goto("/#/settings?tab=albums&section=tags");
    const names = page.getByTestId("edition-suffixes");
    await names.fill("Archive Mix\n夜の版");
    await page.getByTestId("unsaved-save").click();
    await expect.poll(async () => (await api.json<{ edition_suffixes: string[] }>("get", url)).edition_suffixes)
      .toEqual(["Archive Mix", "夜の版"]);
    await page.reload();
    await expect(names).toHaveValue("Archive Mix\n夜の版");
  } finally {
    await api.json("put", url, { edition_suffixes: original });
  }
});
