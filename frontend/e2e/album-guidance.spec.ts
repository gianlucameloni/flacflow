import type { AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

test("the album guide resumes the same draft and opens a separate whole-album rules preview", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const id = album!.id;
  const getTracks = () => api.json<AlbumTracks>("get", `/api/albums/${id}/tracks`);
  const { tracks } = await getTracks();
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map(track => ({ track_id: track.id, ops: [{ op: "remove", key: "DATE" }, { op: "remove", key: "YEAR" }] })),
  });
  await page.goto("/#/album/" + id);
  const header = page.getByTestId("album-header");
  await expect(header).toContainText("Use the guide to complete DATE.");
  await expect(header).toContainText("Rules would fill ALBUMARTIST");
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  const preview = page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
  await header.getByTestId("run-pipeline").click();
  expect((await preview).postDataJSON()).toMatchObject({ album_ids: [id] });
  await page.keyboard.press("Escape");
  const open = header.getByTestId("normalize-album");
  await open.click();
  await page.getByTestId("norm-include-rules").uncheck();
  const dialog = page.getByTestId("normalization");
  await page.getByTestId("norm-step-2").click();
  const date = dialog.getByRole("textbox", { name: /^DATE / });
  await date.fill("2025");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(open).toContainText("Resume normalization · 3/6");
  await expect(header).toContainText("draft excluded");
  await open.click();
  await expect(date).toHaveValue("2025");
  await page.getByTestId("norm-step-5").click();
  await expect(page.getByTestId("norm-rule-impact")).toBeVisible();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-confirm-ok").click();
  const review = page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
  await page.getByTestId("norm-review-rules").click();
  expect((await review).postDataJSON()).toMatchObject({ album_ids: [id] });
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect((await getTracks()).tracks.map(t => t.tags.DATE)).toEqual(tracks.map(() => ["2025"]));
});
