import { expect, test } from "./fixtures";

test("export selected keeps the chosen albums through preview and start", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const [first, second, other] = await api.albums();
  expect(other).toBeDefined();
  const ids = [first!.id, second!.id].sort((a, b) => a - b);
  const workspace = await api.json<{ id: number }>("get", "/api/workspace");
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  const exportSelected = page.getByTestId("export-selected");
  await expect(exportSelected).toHaveCount(0);
  for (const id of ids) await page.locator(`tr[data-album-id="${id}"]`).getByRole("checkbox").check();
  await expect(exportSelected).toHaveText("Esporta selezionati (2)");
  await expect(page.getByTestId("go-export")).toHaveCount(0);
  const preview = page.waitForRequest("**/api/export/plan");
  await exportSelected.click();
  expect((await preview).postDataJSON()).toMatchObject({ workspace_id: workspace.id, album_ids: ids });

  const choices = page.getByTestId("export-album-row").getByRole("checkbox");
  await expect(choices).toHaveCount(2);
  await expect(page.getByTestId("export-album-row").getByRole("checkbox", { checked: true })).toHaveCount(2);
  await choices.first().uncheck();
  await page.getByTestId("export-step-1").getByRole("button", { name: "Tutti", exact: true }).click();
  await expect(page.getByTestId("export-album-row").getByRole("checkbox", { checked: true })).toHaveCount(2);
  const started = page.waitForRequest((request) => request.url().endsWith("/api/export/runs") && request.method() === "POST");
  await page.getByTestId("start-export").click();
  const body = (await started).postDataJSON() as { workspace_id: number; album_ids: number[] };
  expect(body.workspace_id).toBe(workspace.id);
  expect(body.album_ids.sort((a, b) => a - b)).toEqual(ids);
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  const [run] = await api.json<{ albums: { album_id: number }[] }[]>("get", "/api/export/runs");
  expect(run!.albums.map((album) => album.album_id).sort((a, b) => a - b)).toEqual(ids);

  await page.getByRole("link", { name: "Libreria", exact: true }).click();
  await page.getByRole("link", { name: /^Workspace/ }).first().click();
  await expect(page).toHaveURL(/#\/$/);
  await page.locator(`tr[data-album-id="${other!.id}"]`).getByRole("checkbox").check();
  await exportSelected.click();
  await expect(choices).toHaveCount(1);
  await expect(choices).toBeChecked();
  await expect(page.getByTestId("start-export")).toBeEnabled();
});

test("a blocked selection stays scoped when returning from the album and excluding it", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: [{ track_id: tracks[0]!.id, ops: [{ op: "remove", key: "TRACKNUMBER" }] }],
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  await page.locator(`tr[data-album-id="${album!.id}"]`).getByRole("checkbox").check();
  await page.getByTestId("export-selected").click();

  const openAlbum = page.getByTestId("open-album");
  const start = page.getByTestId("start-export");
  const choices = page.getByTestId("export-album-row").getByRole("checkbox");
  await expect(openAlbum).toBeVisible();
  await expect(start).toBeDisabled();
  await openAlbum.click();
  await page.getByTestId("return-to-export").click();
  await expect(choices).toHaveCount(1);
  await expect(choices).toBeChecked();
  await page.getByTestId("exclude-album").click();
  await expect(choices).not.toBeChecked();
  await expect(start).toBeDisabled();
  await page.getByTestId("export-step-1").getByRole("button", { name: "Tutti", exact: true }).click();
  await expect(choices).toBeChecked();
  await expect(openAlbum).toBeVisible();
  await expect(start).toBeDisabled();
});

test("missing albums and a replaced workspace cannot expand the export scope", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const { id: oldWorkspace } = await api.json<{ id: number }>("get", "/api/workspace");
  const [album] = await api.albums();
  const selection = `${oldWorkspace}:${album!.id},99999`;
  const scopedUrl = `/#/export?selection=${encodeURIComponent(selection)}`;
  const preview = page.waitForRequest("**/api/export/plan");
  await page.goto(scopedUrl);
  expect((await preview).postDataJSON()).toMatchObject({ workspace_id: oldWorkspace, album_ids: [album!.id] });
  await expect(page.getByTestId("export-selection-missing")).toHaveText("1 album selezionato non è più disponibile.");
  await expect(page.getByTestId("export-album-row")).toHaveCount(1);
  await expect(page.getByTestId("start-export")).toBeEnabled();

  await page.goto(`/#/export?selection=${encodeURIComponent(`${oldWorkspace}:99999`)}`);
  const unavailable = page.getByText("Gli album selezionati non sono più disponibili", { exact: true });
  await expect(unavailable).toBeVisible();
  await expect(page.getByTestId("start-export")).toHaveCount(0);

  await api.closeWorkspace();
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [current] = await api.albums();
  const [profile] = await api.json<{ id: number }[]>("get", "/api/export-profiles");
  const input = { profile_id: profile!.id, destinations: ["flac"], album_ids: [current!.id] };
  const plan = await api.json<{ token: string }>("post", "/api/export/plan", input);
  for (const endpoint of ["plan", "runs"]) {
    const response = await api.req.post(`/api/export/${endpoint}`, {
      data: { ...input, token: plan.token, workspace_id: oldWorkspace },
    });
    expect(response.status()).toBe(409);
  }
  await page.goto(scopedUrl);
  await expect(unavailable).toBeVisible();
  await expect(page.getByTestId("start-export")).toHaveCount(0);
});
