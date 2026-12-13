import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("cleanup only discards post-export edits after confirmation and offers re-export", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });

  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("patch", "/api/tracks/tags", {
    track_ids: [tracks[0]!.id], ops: [{ op: "set", key: "TITLE", values: ["Edited after export"] }],
  });
  await page.goto("/#/cleanup");
  await page.getByRole("radio", { name: /Rimuovi dal workspace/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText("Modifiche non esportate");
  await expect(page.getByTestId("cleanup-blocked")).toHaveCount(0);
  await expect(page.getByTestId("cleanup-back")).toHaveText("Riesporta");
  await page.getByTestId("cleanup-run").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Annulla" }).click();
  await expect(page.getByTestId("cleanup-discard-warning")).toBeVisible();
  await page.getByTestId("cleanup-run").click();
  await dialog.getByRole("button", { name: "Scarta modifiche e rimuovi" }).click();
  await expect(page.getByTestId("cleanup-report")).toBeVisible();
});

test("missing output disables delete and identifies the path while keep remains available", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
  const lost = listFiles(state.exportFlac).find((f) => f.endsWith(".flac"))!;
  fs.unlinkSync(path.join(state.exportFlac, lost));
  await page.getByTestId("cleanup-open").click();
  await expect(page.getByRole("radio", { name: /Elimina sorgenti/ })).toBeDisabled();
  await page.getByRole("radio", { name: /Rimuovi dal workspace/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText(path.basename(lost));
  await expect(page.getByTestId("cleanup-run")).toBeEnabled();
});

test("archive only requires choosing the excluded folder and shows its destination and history", async ({ api, page, state }) => {
  const purchase = path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum");
  const workspace = "Archive-only review";
  const exported = `${workspace}/Original`;
  const excluded = `${workspace}/Other version`;
  fs.cpSync(purchase, path.join(state.source, exported), { recursive: true });
  fs.cpSync(purchase, path.join(state.source, excluded), { recursive: true });

  try {
    await api.openWorkspace(workspace);
    await api.applyPipeline();
    const albums = await api.json<{ id: number; folder_rel: string }[]>("get", "/api/albums");
    const [profile] = await api.json<{ id: number }[]>("get", "/api/export-profiles");
    const inputs = {
      profile_id: profile!.id,
      destinations: ["flac"],
      album_ids: [albums.find((a) => a.folder_rel === exported)!.id],
    };
    const plan = await api.json<{ token: string }>("post", "/api/export/plan", inputs);
    const run = await api.json<{ id: number }>("post", "/api/export/runs", { ...inputs, token: plan.token });
    await expect.poll(async () => (await api.json<{ status: string }>("get", `/api/export/runs/${run.id}`)).status).toBe("done");

    await page.goto("/#/cleanup");
    await page.getByRole("radio", { name: /Archivia originali/ }).check();
    const archiveOnly = page.getByRole("checkbox", { name: `Archivia soltanto ${excluded}` });
    await expect(archiveOnly).not.toBeChecked();
    await expect(page.getByTestId("archive-row-from")).toHaveText([exported]);
    await archiveOnly.check();
    const row = page.getByTestId("archive-album-row").filter({ hasText: excluded });
    await expect(row.getByTestId("archive-row-to")).toHaveText(path.join(state.archive, excluded));
    await expect(row).toContainText("Archivia soltanto");
    await page.getByTestId("cleanup-run").click();
    await expect(page.getByTestId("cleanup-report")).toContainText("Archivia soltanto");
    const history = await api.json<{ archive: { from: string; archive_only: boolean }[] }>("get", "/api/export-history");
    expect(history.archive.find((m) => m.from === excluded)?.archive_only).toBe(true);
    expect(fs.existsSync(path.join(state.source, excluded))).toBe(false);
    expect(listFiles(path.join(state.archive, excluded))).toEqual(listFiles(purchase));
  } finally {
    fs.rmSync(path.join(state.source, workspace), { recursive: true, force: true });
    fs.rmSync(path.join(state.archive, workspace), { recursive: true, force: true });
  }
});
