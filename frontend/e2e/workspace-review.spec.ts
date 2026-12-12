import { expect, test } from "./fixtures";

test("Review groups disc-total findings across albums and updates the count after fixes and dismissals", async ({ page, api }) => {
  await api.json("put", "/api/settings/general", { cover_min_side: 1000 });
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  expect(albums.length).toBeGreaterThan(1);
  for (const album of albums) {
    const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`);
    await api.json("post", "/api/tracks/edit", {
      items: tracks.map((track) => ({ track_id: track.id, ops: [{ op: "set", key: "DISCTOTAL", values: ["99"] }] })),
    });
  }

  await page.goto("/#/");
  const tab = page.getByRole("tab", { name: /^Revisione/ });
  await tab.click();
  await expect(tab).toHaveText(`Revisione (${albums.length})`);
  const review = page.getByTestId("workspace-review");
  const discTotals = review.getByRole("heading", { name: `Totali dei dischi (${albums.length})` });
  await expect(discTotals).toBeVisible();
  const decisions = review.getByTestId("review-decisions").getByTestId("status-item");
  await expect(decisions).toHaveCount(albums.length);
  for (const album of albums) {
    await expect(review.getByTestId("review-decisions").locator(`a[href$="/album/${album.id}"]`)).toBeVisible();
  }
  await expect(review.getByTestId("review-suggestions").getByTestId("suggestion-item").first()).toBeVisible();

  await decisions.first().getByTestId("finding-action").click();
  await expect(decisions).toHaveCount(albums.length - 1);
  await page.getByTestId("toast-action").click();
  await expect(decisions).toHaveCount(albums.length);

  for (let remaining = albums.length; remaining > 0; remaining--) {
    await decisions.first().getByTestId("finding-keep").click();
    await expect(decisions).toHaveCount(remaining - 1);
  }
  await expect(tab).toHaveText("Revisione");
  await expect(review.getByText("Nessun blocco o decisione da rivedere")).toBeVisible();
  await expect(review.getByTestId("review-suggestions")).toBeVisible();
});

test("Review sends a missing required field directly to the focused album editor", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((track) => ({ track_id: track.id, ops: [{ op: "remove", key: "DATE" }, { op: "remove", key: "YEAR" }] })),
  });
  await api.applyPipeline();

  await page.goto("/#/");
  await page.getByRole("tab", { name: /^Revisione/ }).click();
  const missing = page.getByTestId("review-decisions").getByTestId("review-group").filter({ hasText: "Tag mancanti" });
  await missing.getByRole("button", { name: "Compila DATE →" }).click();
  await expect(page).toHaveURL(new RegExp(`/album/${album!.id}\\?focus=DATE`));
  await expect(page.getByTestId("field-DATE").getByRole("textbox", { name: "DATE" })).toBeFocused();
  await page.goBack();
  await expect(page.getByTestId("workspace-review")).toBeVisible();
});
