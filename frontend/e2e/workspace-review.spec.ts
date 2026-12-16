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
  // Dismissing disc totals closes that queue, but the pending albums still lack DATE.
  await expect(review.getByTestId("review-decisions")).toHaveCount(0);
  await expect(review.getByTestId("preparation-gaps")).toContainText("DATE");
  await expect(review.getByText("Nessun blocco o decisione da rivedere")).toHaveCount(0);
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

test("guided Review navigates by keyboard, resumes from an album and advances after applying a fix", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  for (const album of albums.slice(0, 2)) {
    const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`);
    await api.json("post", "/api/tracks/edit", {
      items: tracks.map((track) => ({ track_id: track.id, ops: [{ op: "set", key: "DISCTOTAL", values: ["99"] }] })),
    });
  }

  await page.goto("/#/");
  await page.getByRole("tab", { name: /^Revisione/ }).click();
  await page.getByRole("button", { name: "Avvia la revisione guidata" }).click();
  const guided = page.getByTestId("guided-review");
  const position = guided.getByRole("status");
  await expect(position).toHaveText("1 di 2 aperte");
  await expect(guided.getByRole("button", { name: "Segnalazione precedente" })).toBeDisabled();
  await page.keyboard.press("j");
  await expect(position).toHaveText("2 di 2 aperte");
  await expect(guided.getByRole("button", { name: "Segnalazione successiva" })).toBeDisabled();
  await guided.getByRole("link").click();
  await page.getByTestId("album-header").getByRole("link", { name: "Workspace" }).click();
  await expect(position).toHaveText("2 di 2 aperte");

  await page.keyboard.press("k");
  await expect(position).toHaveText("1 di 2 aperte");
  const apply = guided.getByRole("button", { name: /Imposta DISCTOTAL.*e prosegui/ });
  await page.route("**/api/albums/*/set-disc-total", (route) => route.fulfill({ status: 409, json: { detail: "Finding changed" } }), { times: 1 });
  await apply.click();
  await expect(page.getByText("Finding changed")).toBeVisible();
  await expect(position).toHaveText("1 di 2 aperte");

  await apply.click();
  await expect(position).toHaveText("1 di 1 aperte");
  await expect(guided.getByRole("link")).toHaveAttribute("href", new RegExp(`/album/${albums[1]!.id}$`));
  await guided.getByRole("button", { name: "Torna all’elenco" }).click();
  await expect(guided).toHaveCount(0);
  await expect(page.getByTestId("review-decisions").getByTestId("status-item")).toHaveCount(1);
});

test("bulk Review previews album-specific values, rejects stale approvals and applies the selection as one undoable edit", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  const tracks = new Map<number, number[]>();
  for (const album of albums) {
    const data = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`);
    tracks.set(album.id, data.tracks.map((track) => track.id));
    await api.json("post", "/api/tracks/edit", {
      items: data.tracks.map((track) => ({ track_id: track.id, ops: [{ op: "set", key: "DISCTOTAL", values: ["99"] }] })),
    });
  }

  await page.goto("/#/");
  await page.getByRole("tab", { name: /^Revisione/ }).click();
  await page.getByRole("button", { name: /^Anteprima correzioni DISCTOTAL/ }).click();
  const dialog = page.getByTestId("review-bulk-dialog");
  const rows = dialog.getByTestId("review-bulk-album");
  await expect(rows).toHaveCount(albums.length);
  await expect(rows.filter({ hasText: "Imposta DISCTOTAL a 1" }).first()).toBeVisible();
  await expect(rows.filter({ hasText: "Imposta DISCTOTAL a 2" }).first()).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Correggi 0 album" })).toBeDisabled();
  await rows.nth(0).getByRole("checkbox").check();
  await rows.nth(1).getByRole("checkbox").check();

  await api.json("post", "/api/tracks/edit", {
    items: [{ track_id: tracks.get(albums[1]!.id)![0], ops: [{ op: "set", key: "DISCTOTAL", values: ["98"] }] }],
  });
  const apply = dialog.getByRole("button", { name: "Correggi 2 album" });
  await apply.click();
  await expect(dialog.getByRole("alert")).toContainText("Le segnalazioni sono cambiate");
  const historyAfterStale = await api.json<{ cursor: number }>("get", "/api/history");
  await dialog.getByRole("button", { name: "Aggiorna anteprima" }).click();
  await expect(dialog.getByRole("button", { name: "Correggi 0 album" })).toBeDisabled();
  await expect(rows.nth(0)).toContainText("99");
  await expect(rows.nth(1)).toContainText("98");

  await rows.nth(0).getByRole("checkbox").check();
  await rows.nth(1).getByRole("checkbox").check();
  await apply.click();
  await expect(dialog).toHaveCount(0);
  const remaining = page.getByTestId("review-decisions").getByTestId("status-item");
  await expect(remaining).toHaveCount(albums.length - 2);
  const historyAfterApply = await api.json<{ cursor: number }>("get", "/api/history");
  expect(historyAfterApply.cursor).toBe(historyAfterStale.cursor + 1);
  await page.getByTestId("toast-action").click();
  await expect(remaining).toHaveCount(albums.length);
});

test("a new workspace starts with albums even if the previous one was in Review", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  const review = page.getByRole("tab", { name: /^Revisione/ });
  await review.click();
  await page.reload();
  await expect(review).toHaveAttribute("aria-selected", "true");
  await api.closeWorkspace();
  await api.openWorkspace("Acquisti/HDtracks");
  await page.reload();
  await expect(page.getByRole("tab", { name: /per album/i })).toHaveAttribute("aria-selected", "true");
});
