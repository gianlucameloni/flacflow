import { expect, test } from "./fixtures";

// DESIGN 18.14: Settings by workflow phase: a left nav of groups and sections, deep links (?tab=<group>&section=<id>),
// the old tab names as aliases, one save bar with the leave guard, the automatic mode table and the cross-links.

const SECTIONS: Record<string, string[]> = {
  albums: ["source", "recognition", "rules", "tags", "formats", "checks", "online"],
  export: ["profiles", "encoders", "names", "history"],
  cleanup: ["archive"],
  library: ["home", "playback", "equalizer", "listeners", "privacy", "lastfm", "subsonic"],
  automation: ["purchases", "auto", "notifications", "media", "hooks"],
  system: ["language", "appearance", "performance", "backup", "transfer", "experimental", "info"],
};

const content = (page: import("@playwright/test").Page) => page.getByTestId("settings-content");

test("every group and section is reachable from the nav", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=rules");
  await expect(page.getByRole("heading", { name: "Impostazioni" })).toBeVisible();
  await expect(page.getByText("Scegli una sezione o cerca un’impostazione per nome.")).toBeVisible();
  for (const [group, sections] of Object.entries(SECTIONS)) {
    await expect(page.getByTestId(`settings-nav-group-${group}`)).toBeVisible();
    for (const s of sections) {
      await page.getByTestId(`settings-nav-${group}-${s}`).click();
      await expect(content(page)).toHaveAttribute("data-section", `${group}#${s}`);
      await expect(page.getByTestId(`section-${s}`)).toBeVisible();
      await expect(page.getByTestId(`settings-nav-${group}-${s}`)).toHaveAttribute("aria-current", "page");
      // every section says where it takes effect
      await expect(page.getByTestId(`section-${s}`).getByTestId("section-effect")).toBeVisible();
    }
  }
});

test("the wider desktop nav leaves room for encoder settings in Archivio", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.theme", "archivio"));
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.goto("/#/settings?tab=export&section=encoders");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "archivio");
  await expect(page.getByTestId("section-encoders").locator("select").first()).toBeVisible();
  const nav = page.getByTestId("settings-nav");
  await expect(nav).toHaveCSS("width", "256px");
  expect(await content(page).evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await page.setViewportSize({ width: 1023, height: 900 });
  await expect(nav).toHaveCSS("width", "224px");
});

test("the nav is a select on narrow screens", async ({ page }) => {
  await page.setViewportSize({ width: 600, height: 900 });
  await page.goto("/#/settings?tab=albums&section=rules");
  await expect(page.getByTestId("settings-nav")).toBeHidden();
  await page.getByTestId("settings-nav-select").selectOption("automation#auto");
  await expect(content(page)).toHaveAttribute("data-section", "automation#auto");
  await page.getByTestId("settings-nav-select").selectOption("system#experimental");
  await expect(page.getByTestId("section-experimental")).toBeVisible();
});

test("the old tab names land on the right section", async ({ page }) => {
  const aliases: [string, string][] = [
    ["providers", "albums#rules"],
    ["provider", "albums#rules"],
    ["export", "export#profiles"],
    ["template", "export#profiles"],
    ["general", "albums#source"],
    ["fields", "albums#tags"],
    ["notifications", "automation#notifications"],
    ["media", "automation#media"],
    ["media-servers", "automation#media"],
    ["after-export", "automation#media"],
    ["hooks", "automation#hooks"],
    ["backup", "system#backup"],
    ["file", "system#backup"],
    ["import", "system#backup"],
    ["import-export", "system#backup"],
  ];
  await page.goto("/#/settings");
  for (const [old, wanted] of aliases) {
    await page.goto(`/#/settings?tab=${old}`);
    await expect(content(page)).toHaveAttribute("data-section", wanted);
  }
  // the choice remembered by an older version (a tab name) is mapped too
  await page.evaluate(() => localStorage.setItem("flacflow.settingsTab", JSON.stringify("general")));
  await page.goto("/#/");
  await page.goto("/#/settings");
  await page.reload();
  await expect(content(page)).toHaveAttribute("data-section", "albums#source");
});

test("a section deep link, with a provider", async ({ page, api }) => {
  const { providers } = await api.json<{ providers: { id: number; name: string }[] }>("get", "/api/providers");
  expect(providers.length).toBeGreaterThan(1);
  const second = providers[1]!;
  await page.goto(`/#/settings?tab=albums&section=rules&provider=${second.id}`);
  await expect(content(page)).toHaveAttribute("data-section", "albums#rules");
  await expect(page.getByTestId("section-rules").getByRole("textbox", { name: "Nome", exact: true }).first()).toHaveValue(second.name);
  await page.goto("/#/settings?tab=export&section=names");
  await expect(page.getByTestId("section-names")).toBeVisible();
  await expect(page.getByTestId("intl-format")).toBeVisible();
  await expect(page.getByTestId("sanitize-row-fixed")).toHaveCount(9);
});

test("automatic mode: one row per provider, showing the profile name", async ({ page, api }) => {
  const { providers } = await api.json<{ providers: { id: number; name: string; auto: Record<string, unknown> }[] }>("get", "/api/providers");
  const profiles = await api.json<{ id: number; name: string }[]>("get", "/api/export-profiles");
  const first = providers[0]!;
  const before = first.auto;
  try {
    await api.json("patch", `/api/providers/${first.id}`, { auto: { ...before, export_profile_id: profiles[0]!.id } });
    await page.goto("/#/settings?tab=automation&section=auto");
    const rows = page.getByTestId("auto-row");
    await expect(rows).toHaveCount(providers.length);
    const row = page.locator(`[data-testid=auto-row][data-provider-id="${first.id}"]`);
    await expect(row.getByTestId("auto-row-profile")).toHaveText(profiles[0]!.name);
    // the editor of a row is the existing one, collapsed until asked for
    await expect(page.getByTestId("auto-enabled").first()).toBeHidden();
    await row.getByTestId("auto-row-edit").click();
    await expect(page.locator(`[data-testid=auto-row-editor][data-provider-id="${first.id}"]`).getByTestId("auto-enabled")).toBeVisible();
    // the provider editor in Rules points here
    await page.goto(`/#/settings?tab=albums&section=rules&provider=${first.id}`);
    await page.getByTestId("provider-auto-link").click();
    await expect(content(page)).toHaveAttribute("data-section", "automation#auto");
  } finally {
    await api.json("patch", `/api/providers/${first.id}`, { auto: before });
  }
});

test("unsaved changes in one section: leaving asks first", async ({ page, api }) => {
  const general = await api.json<{ cover_min_side: number; default_cover_min_side: number }>("get", "/api/settings/general");
  await page.goto("/#/settings?tab=albums&section=checks");
  const input = page.getByTestId("cover-min-side");
  await expect(input).toHaveValue(String(general.cover_min_side));
  await input.fill("1234");
  await expect(page.getByTestId("unsaved-bar")).toBeVisible();
  const search = page.getByRole("searchbox");
  await search.fill("MusicBrainz");
  // the nav goes through the leave guard
  await page.getByTestId("settings-nav-albums-recognition").click();
  await expect(page.getByTestId("leave-discard")).toBeVisible();
  await expect(content(page)).toHaveAttribute("data-section", "albums#checks");
  await page.getByTestId("leave-discard").click();
  await expect(content(page)).toHaveAttribute("data-section", "albums#recognition");
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await expect(search).toHaveValue("MusicBrainz");
  await search.clear();
  await page.getByTestId("settings-nav-albums-checks").click();
  await expect(page.getByTestId("cover-min-side")).toHaveValue(String(general.cover_min_side));
  // a partial save: only this section's keys are sent and the rest is untouched
  await page.getByTestId("cover-min-side").fill("1000");
  await page.getByTestId("unsaved-save").click();
  await expect.poll(async () => (await api.json<{ cover_min_side: number }>("get", "/api/settings/general")).cover_min_side).toBe(1000);
  // «Ripristina predefinito» of a numeric field
  await page.getByTestId("cover-min-side-default").click();
  await expect(page.getByTestId("cover-min-side")).toHaveValue(String(general.default_cover_min_side));
  await page.getByTestId("unsaved-discard").click();
});

test("the Export mode links to the titles format", async ({ page }) => {
  await page.goto("/#/settings?tab=export&section=profiles");
  const advanced = page.getByTestId("advanced-flac");
  await advanced.locator("summary").click();
  await advanced.getByTestId("intl-format-link-flac").click();
  await expect(content(page)).toHaveAttribute("data-section", "export#names");
  await expect(page.getByTestId("intl-format")).toBeVisible();
});

test("the history section replaces the page-header link", async ({ page }) => {
  await page.goto("/#/settings?tab=export&section=history");
  await expect(page.getByTestId("history-retention-days")).toBeVisible();
  await page.getByTestId("history-link").click();
  await expect(page).toHaveURL(/#\/tools\/history/);
});

test("the Discogs token is removed through the save bar", async ({ page, api }) => {
  await page.goto("/#/settings?tab=albums&section=online");
  const state = page.getByTestId("discogs-token-state");
  await expect(state).toBeVisible();
  if ((await api.json<{ discogs_token: string }>("get", "/api/settings/general")).discogs_token === "none") {
    await page.getByTestId("discogs-token").fill("e2e-token");
    await page.getByTestId("unsaved-save").click();
    await expect.poll(async () => (await api.json<{ discogs_token: string }>("get", "/api/settings/general")).discogs_token).toBe("setting");
  }
  await page.getByTestId("discogs-token-clear").click();
  await expect(page.getByTestId("unsaved-bar")).toBeVisible(); // not removed yet
  expect((await api.json<{ discogs_token: string }>("get", "/api/settings/general")).discogs_token).toBe("setting");
  await page.getByTestId("unsaved-save").click();
  await expect.poll(async () => (await api.json<{ discogs_token: string }>("get", "/api/settings/general")).discogs_token).toBe("none");
});

test("the fanart.tv key can be tested, saved, and removed independently of Discogs", async ({ page, api }) => {
  const key = "x".repeat(32);
  const settings = "/api/settings/general";
  const checkPath = `${settings}/test-fanart`;
  const credentials = () => api.json<{ fanart_api_key: string; discogs_token: string }>("get", settings);
  const nextSave = () => page.waitForRequest((request) =>
    request.method() === "PUT" && new URL(request.url()).pathname === settings,
  );
  await page.route(`**${checkPath}`, (route) => route.fulfill({ json: { status: "valid" } }));
  await api.json("put", settings, { discogs_token: "e2e-token", fanart_api_key: "" });
  try {
    await page.goto("/#/settings?tab=albums&section=online");
    const input = page.getByTestId("fanart-key");
    const testKey = page.getByTestId("fanart-test");
    await expect(input).toHaveAttribute("type", "password");
    await expect(testKey).toBeDisabled();
    await input.fill(` ${key} `);
    const verifying = page.waitForRequest(`**${checkPath}`);
    await testKey.click();
    const verification = await verifying;
    expect(verification.method()).toBe("POST");
    expect(verification.postDataJSON()).toEqual({ key });
    await expect(page.getByTestId("fanart-result")).toHaveText("Chiave valida");
    expect(await credentials()).toMatchObject({ fanart_api_key: "none", discogs_token: "setting" });

    const saving = nextSave();
    await page.getByTestId("unsaved-save").click();
    expect((await saving).postDataJSON()).toEqual({ fanart_api_key: key });
    await expect(page.getByTestId("fanart-key-state")).toHaveText("impostato");
    await expect(input).toHaveValue("");
    await expect.poll(credentials).toMatchObject({ fanart_api_key: "setting", discogs_token: "setting" });

    await page.getByTestId("fanart-key-clear").click();
    await expect(page.getByTestId("unsaved-bar")).toBeVisible();
    await expect(testKey).toBeDisabled();
    expect(await credentials()).toMatchObject({ fanart_api_key: "setting", discogs_token: "setting" });
    const removing = nextSave();
    await page.getByTestId("unsaved-save").click();
    expect((await removing).postDataJSON()).toEqual({ fanart_api_key: "" });
    await expect(page.getByTestId("fanart-key-state")).toHaveText("non impostato");
    await expect.poll(credentials).toMatchObject({ fanart_api_key: "none", discogs_token: "setting" });
  } finally {
    await api.json("put", settings, { fanart_api_key: "", discogs_token: "" });
  }
});

test("the environment fanart.tv key can be tested from its read-only field", async ({ page }) => {
  const settings = "/api/settings/general";
  const checkPath = `${settings}/test-fanart`;
  await page.route(`**${settings}`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), fanart_api_key: "env" } });
  });
  await page.route(`**${checkPath}`, (route) => route.fulfill({ json: { status: "valid" } }));
  await page.goto("/#/settings?tab=albums&section=online");

  const input = page.getByTestId("fanart-key");
  await expect(page.getByTestId("fanart-key-state")).toHaveText("da variabile d'ambiente");
  await expect(input).toBeDisabled();
  await expect(input).toHaveValue("");
  await expect(page.getByTestId("fanart-key-clear")).toHaveCount(0);

  const verifying = page.waitForRequest(`**${checkPath}`);
  await page.getByTestId("fanart-test").click();
  const verification = await verifying;
  expect(verification.method()).toBe("POST");
  expect(verification.postDataJSON()).toEqual({});
  await expect(page.getByTestId("fanart-result")).toHaveText("Chiave valida");
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
});

test("System › Info shows the version and the environment configuration", async ({ page }) => {
  await page.goto("/#/settings?tab=system&section=info");
  await expect(page.getByTestId("info-version")).not.toBeEmpty();
  await expect(page.getByTestId("info-staging")).toContainText("staging");
  await expect(page.getByTestId("info-lrclib")).toContainText("http");
  await expect(page.getByTestId("info-hosts")).not.toBeEmpty();
});

test("environment credentials show set without exposing the values", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.route("**/api/settings/general", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), discogs_token: "env", fanart_api_key: "env" } });
  });
  await page.goto("/#/settings?tab=albums&section=online");
  for (const id of ["discogs-token", "fanart-key"]) {
    const field = page.getByTestId(id);
    await expect(field).toBeDisabled();
    await expect(field).toHaveValue("");
    await expect(field).toHaveAttribute("placeholder", "set");
    await expect(page.getByTestId(`${id}-state`)).toHaveText("from environment");
  }
});

test("the last section and search fit together before scrolling the page", async ({ page }) => {
  await page.setViewportSize({ width: 1512, height: 916 });
  await page.goto("/#/settings?tab=albums&section=online");
  const nav = page.getByTestId("settings-nav");
  const search = nav.getByRole("searchbox");
  await nav.locator("[data-settings-list]").evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect(page.getByTestId("settings-nav-system-info")).toBeInViewport({ ratio: 1 });
  await expect(search).toBeInViewport({ ratio: 1 });
  await search.fill("TOKEN discogs");
  await expect(nav.getByRole("button")).toHaveCount(1);
  await expect(page.getByTestId("settings-nav-albums-online")).toBeVisible();
});

test("save the audio process limit for the next launch", async ({ page, api }) => {
  await page.goto("/#/settings?tab=system&section=performance");
  const input = page.getByTestId("max-encoders");
  await expect(input).toHaveValue("2");
  await input.fill("33");
  await expect(page.getByTestId("unsaved-save")).toBeDisabled();
  await input.fill("6");
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  expect(await api.json("get", "/api/settings/general")).toMatchObject({ max_encoders: 6, active_encoders: 2 });
  await page.reload();
  await expect(input).toHaveValue("6");
  await page.getByTestId("max-encoders-default").click();
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
});

test("recent checks have a shared retention period independent of audio workers", async ({ page, api }) => {
  await page.goto("/#/settings?tab=system&section=performance");
  const input = page.getByTestId("review-retention");
  await expect(input).toHaveValue("1440");
  for (const invalid of ["14", "10081", "1.5"]) {
    await input.fill(invalid);
    await expect(page.getByTestId("unsaved-save")).toBeDisabled();
  }
  await input.fill("10080");
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  expect(await api.json("get", "/api/settings/general")).toMatchObject({ review_retention_minutes: 10080, max_encoders: 2 });
  await page.reload();
  await expect(input).toHaveValue("10080");
  await page.getByTestId("review-retention-default").click();
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await expect(input).toHaveValue("1440");
});
