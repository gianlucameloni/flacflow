import type { Page } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

// DESIGN 18.12: the compact album header, the "Da rivedere" strip, the Info album popover and the Edit panel album mode.

interface Trk {
  id: number;
  tags: Record<string, string[]>;
}

async function tracksOf(api: Api, albumId: number) {
  return (await api.json<{ tracks: Trk[] }>("get", `/api/albums/${albumId}/tracks`)).tracks;
}

/** The HDtracks album with a DISCTOTAL that says 2 discs (a decision) and a Japanese name (an international titles suggestion). */
async function decisionAndSuggestion(api: Api) {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const tracks = await tracksOf(api, album!.id);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((t) => ({
      track_id: t.id,
      ops: [
        { op: "set", key: "DISCTOTAL", values: ["2"] },
        { op: "set", key: "ALBUM", values: ["君の名は。"] },
      ],
    })),
  });
  await api.applyPipeline(); // before it ran, "Regole da applicare" hides what the rules would fix
  return album!;
}

async function gotoAlbum(page: Page, id: number) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/#/album/${id}`);
  await expect(page.getByTestId("track-grid")).toBeVisible();
}

test("album header: title, meta line, Regole, Applica regole, Export; no status pill", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await gotoAlbum(page, album!.id);
  const header = page.getByTestId("album-header");
  await expect(header.getByRole("heading", { level: 1 })).toContainText("Night Signals");
  await expect(header.getByTestId("album-meta")).toContainText("Yuki Tanaka");
  await expect(header.getByTestId("album-meta")).toContainText("FLAC");
  await expect(header.getByTestId("more-button")).toHaveCount(0);
  await expect(page.getByTestId("action-bar").getByTestId("more-button")).toBeVisible();
  await expect(header.getByTestId("album-guide-options")).toBeVisible();
  await expect(header.getByTestId("normalize-album")).toBeVisible();
  await expect(header.getByTestId("run-pipeline")).toHaveCount(0);
  await expect(header.getByTestId("go-export")).toBeVisible();
  await expect(header.getByTestId("details-toggle")).toContainText("Info album");
  await expect(page.getByTestId("status-pill")).toHaveCount(0);
});

test("To review strip: a decision and a suggestion, only the decision counts; hide; collapses on selection", async ({ page, api }) => {
  const album = await decisionAndSuggestion(api);
  await gotoAlbum(page, album.id);
  const [summary] = await api.json<{ findings: { tier: string; dismissed: boolean }[] }[]>("get", "/api/albums");
  const counted = summary!.findings.filter((f) => f.tier !== "note" && !f.dismissed).length;
  expect(counted).toBeGreaterThanOrEqual(1);

  const strip = page.getByTestId("review-strip");
  await expect(page.getByTestId("strip-head")).toContainText(`Da rivedere (${counted})`);
  await expect(strip.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" })).toBeVisible();
  const sug = strip.getByTestId("suggestion-item");
  await expect(sug).toHaveCount(1);
  await expect(sug).toContainText("suggerimento");
  await expect(sug.getByTestId("suggestion-lookup")).toHaveCount(0);
  await expect(sug.getByTestId("suggestion-review")).toHaveCount(0);
  await expect(sug.getByTestId("finding-keep")).toHaveText("Non serve");
  await expect(strip.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" }).getByTestId("finding-keep")).toHaveText("Lascia così");
  // the decision comes before the suggestion
  const order = await strip.locator("li[data-testid=status-item], li[data-testid=suggestion-item]").evaluateAll((els) => els.map((e) => e.getAttribute("data-testid")));
  expect(order.lastIndexOf("status-item")).toBeLessThan(order.indexOf("suggestion-item"));

  const action = page.getByTestId("normalize-album");
  const top = () => action.evaluate((el) => el.getBoundingClientRect().top);
  const expandedTop = await top();
  // hide: one summary line, remembered for the user across reloads
  await page.getByTestId("strip-toggle").click();
  await expect(strip).toHaveAttribute("data-collapsed", "1");
  await expect(page.getByTestId("strip-summary")).toContainText("DISCTOTAL dice 2 dischi");
  await expect(strip.getByTestId("suggestion-item")).toHaveCount(0);
  expect(Math.abs((await top()) - expandedTop)).toBeLessThan(1);
  await page.reload();
  await expect(page.getByTestId("review-strip")).toHaveAttribute("data-collapsed", "1");
  await page.getByTestId("strip-toggle").click();
  await expect(page.getByTestId("review-strip")).not.toHaveAttribute("data-collapsed", "1");

  // a selection collapses it by itself, and clearing the selection brings it back
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(page.getByTestId("review-strip")).toHaveAttribute("data-collapsed", "1");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-strip")).not.toHaveAttribute("data-collapsed", "1");

  // Not needed dismisses the suggestion without counting it (it goes to Kept as is)
  await page.getByTestId("review-strip").getByTestId("suggestion-item").getByTestId("finding-keep").click();
  await expect(page.getByTestId("suggestion-item")).toHaveCount(0);
  await expect(page.getByTestId("strip-head")).toContainText(`Da rivedere (${counted})`);
});

test("nothing to review: one green line", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  await api.applyPipeline();
  const [album] = await api.albums();
  await gotoAlbum(page, album!.id);
  const line = page.getByTestId("review-ok");
  await expect(line).toContainText("Tag obbligatori completi");
  await expect(page.getByTestId("review-strip")).toHaveCount(0);
});

test("Edit panel, nothing selected: the album fields, written to every track", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await gotoAlbum(page, album!.id);
  const n = (await tracksOf(api, album!.id)).length;

  const panel = page.getByTestId("side-panel");
  await expect(panel).toHaveAttribute("data-mode", "album");
  await expect(page.getByTestId("panel-title")).toHaveText(`Album · tutte le ${n} tracce`);
  for (const k of ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"]) await expect(panel.getByTestId(`field-${k}`)).toBeVisible();
  await expect(panel.getByTestId("field-TITLE")).toHaveCount(0);
  await expect(panel.getByTestId("panel-footer")).toContainText("Seleziona una o più tracce per modificare TITLE, ARTIST, numeri…");
  await expect(panel.getByTestId("customize-fields")).toHaveText("Modifica campi");

  const input = panel.getByTestId("field-ALBUM").getByRole("textbox", { name: "ALBUM" });
  await input.fill("Album (UX edit B)");
  await input.press("Enter");
  await expect
    .poll(async () => (await tracksOf(api, album!.id)).every((t) => t.tags.ALBUM?.[0] === "Album (UX edit B)"))
    .toBe(true);

  // with a selection: track fields first, then the group of the shared album fields, open by default
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(panel).not.toHaveAttribute("data-mode", "album");
  await expect(panel.getByTestId("field-TITLE")).toBeVisible();
  const shared = panel.getByTestId("shared-fields");
  await expect(shared).toContainText("Campi album (condivisi) · 8");
  await expect(shared.getByTestId("field-ALBUM")).toBeVisible();
  await shared.locator("summary").click(); // it can still be collapsed
  await expect(shared.getByTestId("field-ALBUM")).toBeHidden();
});

test("a missing DATE shows inline in the panel, and 'Compila DATE →' focuses it", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const tracks = await tracksOf(api, album!.id);
  await api.json("post", "/api/tracks/edit", { items: tracks.map((t) => ({ track_id: t.id, ops: [{ op: "remove", key: "DATE" }, { op: "remove", key: "YEAR" }] })) });
  await api.applyPipeline();
  await gotoAlbum(page, album!.id);

  const item = page.getByTestId("status-item").filter({ has: page.locator("[data-testid=finding-action]", { hasText: "Compila DATE →" }) });
  await expect(item).toHaveCount(1);
  const field = page.getByTestId("side-panel").getByTestId("field-DATE");
  await expect(field.getByTestId("field-finding")).toContainText(`mancante su ${tracks.length} tracce`);

  // from a selection: the click goes back to the album fields and puts the cursor in DATE
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(page.getByTestId("side-panel")).not.toHaveAttribute("data-mode", "album");
  await page.getByTestId("strip-toggle").click(); // the strip is collapsed while something is selected
  await item.getByTestId("finding-action").click();
  await expect(page.getByTestId("side-panel")).toHaveAttribute("data-mode", "album");
  await expect(page.getByTestId("side-panel").getByTestId("field-DATE").getByRole("textbox", { name: "DATE" })).toBeFocused();
});

test("Settings › Albums and tags › Tags: the album-wide tags change the panel and stay in the schema", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  // ORIGINALDATE is album-wide by default: edited once for the whole album
  await gotoAlbum(page, album!.id);
  await expect(page.getByTestId("side-panel").getByTestId("field-ORIGINALDATE")).toBeVisible();

  await page.goto("/#/settings?tab=albums&section=fields"); // the old section name lands on Tags
  const card = page.getByTestId("album-fields-settings");
  await expect(card.getByTestId("album-field-item")).toHaveCount(8);
  await card.locator('[data-testid=album-field-item][data-key="GENRE"]').getByTestId("album-field-remove").click();
  await card.getByTestId("album-field-input").fill("mood");
  await card.getByTestId("album-field-add").click();
  await expect(card.getByTestId("album-field-item").last()).toHaveAttribute("data-key", "MOOD");
  // reorder: move the new one up once
  await card.getByRole("button", { name: "Sposta su MOOD" }).click();
  await page.getByTestId("unsaved-save").click();
  await expect.poll(async () => (await api.json<{ album_fields: string[] }>("get", "/api/settings/general")).album_fields).toEqual([
    "ALBUM", "ALBUMARTIST", "DATE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "MOOD", "COMPILATION",
  ]);
  // an album-wide tag is kept by the whitelist: it joined the recommended tags of the schema
  const schema = (await api.json<{ tag_schema: { recommended: string[] } }>("get", "/api/settings/general")).tag_schema;
  expect(schema.recommended).toContain("MOOD");

  await gotoAlbum(page, album!.id);
  const panel = page.getByTestId("side-panel");
  await expect(panel.getByTestId("field-MOOD")).toBeVisible();
  await expect(panel.getByTestId("field-GENRE")).toHaveCount(0);

  // the link of the panel opens the setting
  await panel.getByTestId("customize-fields").click();
  await expect(page.getByTestId("album-fields-settings")).toBeVisible();
});
