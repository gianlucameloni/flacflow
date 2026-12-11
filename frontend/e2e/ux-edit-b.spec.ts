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
  await expect(header.getByTestId("provider-select")).toBeVisible();
  await expect(header.getByTestId("run-pipeline")).toContainText("Applica regole…");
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
  await expect(sug.getByTestId("suggestion-lookup")).toBeVisible();
  await expect(sug.getByTestId("finding-keep")).toHaveText("Non serve");
  await expect(strip.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" }).getByTestId("finding-keep")).toHaveText("Lascia così");
  // the decision comes before the suggestion
  const order = await strip.locator("li[data-testid=status-item], li[data-testid=suggestion-item]").evaluateAll((els) => els.map((e) => e.getAttribute("data-testid")));
  expect(order.lastIndexOf("status-item")).toBeLessThan(order.indexOf("suggestion-item"));

  // hide: one summary line, remembered for the user across reloads
  await page.getByTestId("strip-toggle").click();
  await expect(strip).toHaveAttribute("data-collapsed", "1");
  await expect(page.getByTestId("strip-summary")).toContainText("DISCTOTAL dice 2 dischi");
  await expect(strip.getByTestId("suggestion-item")).toHaveCount(0);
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
  await expect(line).toContainText("Pronto per l'export");
  await expect(page.getByTestId("review-strip")).toHaveCount(0);
});

test("Info album popover: integrity, and Kept as is with Restore", async ({ page, api }) => {
  const album = await decisionAndSuggestion(api);
  await gotoAlbum(page, album.id);
  await expect(page.getByTestId("album-details")).toHaveCount(0); // not a disclosure of the page any more
  await page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" }).getByTestId("finding-keep").click();
  await expect(page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" })).toHaveCount(0);

  await page.getByTestId("details-toggle").click();
  const info = page.getByTestId("album-details");
  await expect(info).toContainText("Integrità");
  await expect(info).toContainText("Lasciate così (1)");
  await info.getByTestId("status-kept-item").filter({ hasText: "DISCTOTAL dice 2 dischi" }).getByTestId("finding-restore").click();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("album-details")).toHaveCount(0);
  await expect(page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" })).toHaveCount(1);
});

test("Edit panel, nothing selected: the album fields, written to every track", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await gotoAlbum(page, album!.id);
  const n = (await tracksOf(api, album!.id)).length;

  const panel = page.getByTestId("side-panel");
  await expect(panel).toHaveAttribute("data-mode", "album");
  await expect(page.getByTestId("panel-title")).toHaveText(`Album · tutte le ${n} tracce`);
  for (const k of ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "DISCTOTAL", "LABEL", "COMPILATION"]) await expect(panel.getByTestId(`field-${k}`)).toBeVisible();
  await expect(panel.getByTestId("field-TITLE")).toHaveCount(0);
  await expect(panel.getByTestId("panel-footer")).toContainText("Seleziona una o più tracce per modificare TITLE, ARTIST, numeri…");
  await expect(panel.getByTestId("customize-fields")).toHaveText("Personalizza campi…");

  const input = panel.getByTestId("field-ALBUM").getByRole("textbox", { name: "ALBUM" });
  await input.fill("Album (UX edit B)");
  await input.press("Enter");
  await expect
    .poll(async () => (await tracksOf(api, album!.id)).every((t) => t.tags.ALBUM?.[0] === "Album (UX edit B)"))
    .toBe(true);

  // with a selection: track fields first, the album fields in a collapsed group
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(panel).not.toHaveAttribute("data-mode", "album");
  await expect(panel.getByTestId("field-TITLE")).toBeVisible();
  const shared = panel.getByTestId("shared-fields");
  await expect(shared).toContainText("Campi album (condivisi) · 7");
  await expect(shared.getByTestId("field-ALBUM")).toBeHidden();
  await shared.locator("summary").click();
  await expect(shared.getByTestId("field-ALBUM")).toBeVisible();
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

test("Settings › Albums and tags › Album fields: the album fields list changes the panel", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto("/#/settings?tab=albums&section=fields");
  const card = page.getByTestId("album-fields-settings");
  await expect(card.getByTestId("album-field-item")).toHaveCount(7);
  await card.locator('[data-testid=album-field-item][data-key="GENRE"]').getByTestId("album-field-remove").click();
  await card.getByTestId("album-field-input").fill("mood");
  await card.getByTestId("album-field-add").click();
  await expect(card.getByTestId("album-field-item").last()).toHaveAttribute("data-key", "MOOD");
  // reorder: move the new one up once
  await card.getByRole("button", { name: "Sposta su MOOD" }).click();
  await page.getByTestId("unsaved-save").click();
  await expect.poll(async () => (await api.json<{ album_fields: string[] }>("get", "/api/settings/general")).album_fields).toEqual([
    "ALBUM", "ALBUMARTIST", "DATE", "DISCTOTAL", "LABEL", "MOOD", "COMPILATION",
  ]);

  await gotoAlbum(page, album!.id);
  const panel = page.getByTestId("side-panel");
  await expect(panel.getByTestId("field-MOOD")).toBeVisible();
  await expect(panel.getByTestId("field-GENRE")).toHaveCount(0);

  // the link of the panel opens the setting
  await panel.getByTestId("customize-fields").click();
  await expect(page.getByTestId("album-fields-settings")).toBeVisible();
});
