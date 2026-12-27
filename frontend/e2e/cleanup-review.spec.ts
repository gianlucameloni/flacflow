import { checkMobileThemes } from "./mobileThemes";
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
  await page.getByRole("radio", { name: /Conserva originali/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText("Modifiche non esportate");
  await expect(page.getByTestId("cleanup-blocked")).toHaveCount(0);
  await expect(page.getByTestId("cleanup-back")).toHaveText("Riesporta");
  await page.evaluate(() => document.documentElement.style.setProperty("--player-h", "48px"));
  expect(await page.getByTestId("cleanup-footer").evaluate(el => el.getBoundingClientRect().bottom <= innerHeight - 48)).toBe(true);
  await page.evaluate(() => document.documentElement.style.removeProperty("--player-h"));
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
  await page.getByRole("radio", { name: /Conserva originali/ }).check();
  await expect(page.getByTestId("cleanup-albums")).toContainText(path.basename(lost));
  await expect(page.getByTestId("cleanup-run")).toBeEnabled();
});

test("archive copy waits for its own preview, confirms overwrites, and keeps the originals", async ({ api, page, state }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  const workspace = "Archive copy review";
  const rel = `${workspace}/Aria Nova - Spectrum`;
  const source = path.join(state.source, rel);
  const destination = path.join(state.archive, rel);
  fs.cpSync(path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum"), source, { recursive: true });
  const files = listFiles(source);
  const originals = new Map(files.map((file) => [file, fs.readFileSync(path.join(source, file))]));
  const conflict = files.find((file) => file.endsWith(".flac"))!;
  fs.mkdirSync(destination, { recursive: true });
  fs.writeFileSync(path.join(destination, conflict), "existing archive file");

  const copyPreview = Promise.withResolvers<void>();
  try {
    await api.openWorkspace(workspace);
    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
    await page.getByTestId("cleanup-open").click();
    await page.getByRole("radio", { name: /Archive originals/ }).check();
    await expect(page.getByRole("radio", { name: "Move originals", exact: true })).toBeChecked();
    const run = page.getByTestId("cleanup-run");
    await expect(run).toBeEnabled();
    await expect(page.getByTestId("archive-do-not-move")).toHaveCount(0);
    await checkMobileThemes(page, async () => {
      await expect(page.getByTestId("cleanup-recheck")).toBeEnabled();
    });

    await page.route("**/cleanup/archive-preview", async (route) => {
      if (route.request().postDataJSON().copy_only) await copyPreview.promise;
      await route.continue();
    });
    await page.getByRole("radio", { name: "Copy originals", exact: true }).check();
    await expect(run).toBeDisabled();
    await expect(page.getByTestId("cleanup-summary")).toContainText("Copy originals");
    await expect(page.getByTestId("cleanup-preview-progress")).toBeVisible();
    await expect(page.getByText(/Files involved:/)).toHaveCount(0);
    await expect(page.getByText(/next purchase scan/)).toBeVisible();
    copyPreview.resolve();
    await expect(run).toBeEnabled();

    await page.getByTestId("archive-policy-overwrite").check();
    await run.click();
    const confirmation = page.getByRole("dialog", { name: "Overwrite the files?" });
    await expect(confirmation).toContainText("The source files will stay where they are.");
    await confirmation.getByRole("button", { name: "Copy originals" }).click();
    await expect(page.getByTestId("cleanup-report")).toContainText("The original files stayed in the source.");
    await expect(page.getByTestId("cleanup-copied")).toContainText(destination);
    await expect.poll(() => page.evaluate(() => localStorage.getItem("flacflow.archiveCopyOnly"))).toBe("true");
    expect(await api.json<{ status: string }>("get", "/api/workspace")).toMatchObject({ status: "empty" });
    expect(listFiles(source)).toEqual(files);
    expect(listFiles(destination)).toEqual(files);
    for (const [file, original] of originals) {
      expect(fs.readFileSync(path.join(source, file)).equals(original), file).toBe(true);
      expect(fs.readFileSync(path.join(destination, file)).equals(original), file).toBe(true);
    }

    await page.goto("/#/tools/history");
    await expect(page.getByTestId("history-archive").getByRole("listitem").filter({ hasText: rel })).toContainText("Copied");
  } finally {
    copyPreview.resolve();
    fs.rmSync(path.join(state.source, workspace), { recursive: true, force: true });
    fs.rmSync(path.join(state.archive, workspace), { recursive: true, force: true });
  }
});

test("archive only requires choosing the excluded folder and shows its destination and history", async ({ api, page, state }) => {
  const purchase = path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum");
  const workspace = "Archive-only review";
  const exported = `${workspace}/Original`;
  const excluded = `${workspace}/Other version`;
  fs.cpSync(purchase, path.join(state.source, exported), { recursive: true });
  fs.cpSync(purchase, path.join(state.source, excluded), { recursive: true });
  const { archive_rules } = await api.json<{ archive_rules: unknown[] }>("get", "/api/settings/general");

  try {
    await api.json("put", "/api/settings/general", {
      archive_rules: [...archive_rules, { source: excluded, destination: state.archive, keep_from: "source_root" }],
    });
    await api.openWorkspace(workspace);
    const albums = await api.json<{ id: number; folder_rel: string }[]>("get", "/api/albums");
    const chosen = albums.find((a) => a.folder_rel === exported)!.id;
    const review = await api.json<{ workspace_id: number; groups: { token: string }[] }>("get", "/api/workspace/versions");
    await api.json("post", "/api/workspace/versions", {
      workspace_id: review.workspace_id, action: "choose", token: review.groups[0]!.token, album_id: chosen,
    });
    await api.applyPipeline([chosen]);
    const [profile] = await api.json<{ id: number }[]>("get", "/api/export-profiles");
    const inputs = {
      profile_id: profile!.id,
      destinations: ["flac"],
      album_ids: [chosen],
    };
    const plan = await api.json<{ token: string }>("post", "/api/export/plan", inputs);
    const run = await api.json<{ id: number }>("post", "/api/export/runs", { ...inputs, token: plan.token });
    await expect.poll(async () => (await api.json<{ status: string }>("get", `/api/export/runs/${run.id}`)).status).toBe("done");

    await page.goto("/#/cleanup");
    await page.getByRole("radio", { name: /Archivia originali/ }).check();
    await expect(page.getByRole("radio", { name: "Sposta originali", exact: true })).toBeChecked();
    await expect(page.getByRole("radio", { name: "Copia originali", exact: true })).toBeEnabled();
    const archiveOnly = page.getByRole("checkbox", { name: `Archivia soltanto ${excluded}` });
    await expect(archiveOnly).not.toBeChecked();
    await expect(page.getByTestId("archive-row-from")).toHaveText([exported]);
    await expect(page.getByTestId("archive-do-not-move")).toHaveCount(0);
    const defaultGroup = page.locator('[data-group-id="default"]');
    const excludedGroup = page.locator(`[data-group-id="rule:${excluded}"]`);
    await archiveOnly.check();
    const skipDefault = defaultGroup.getByTestId("archive-do-not-move");
    await expect(excludedGroup.getByTestId("archive-do-not-move")).toBeDisabled();
    await skipDefault.click();
    await expect(skipDefault).toBeChecked();
    await archiveOnly.uncheck();
    await expect(page.getByTestId("archive-group")).toHaveCount(1);
    await expect(skipDefault).toBeChecked();
    await expect(page.getByTestId("cleanup-run")).toBeDisabled();
    await skipDefault.click();
    await expect(skipDefault).toHaveCount(0);
    await archiveOnly.check();
    await excludedGroup.getByTestId("archive-group-toggle").click();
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
    await api.json("put", "/api/settings/general", { archive_rules });
    fs.rmSync(path.join(state.source, workspace), { recursive: true, force: true });
    fs.rmSync(path.join(state.archive, workspace), { recursive: true, force: true });
  }
});

test("all unverified albums can be reviewed for archive without enabling deletion", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
  await page.route("**/cleanup?include_unverified=*", async route => {
    const response = await route.fetch();
    const data = await response.json();
    const included = new URL(route.request().url()).searchParams.get("include_unverified") === "true";
    const unverified = data.albums.map((a: {album_id:number;name:string}) => ({
      ...a, reason: { code: "cleanup.unverifiable", params: {n: 1} }, files: ["track.mp3"],
    }));
    data.unverified = data.archive.unverified = unverified;
    data.blocked = unverified.map((a: {album_id:number}) => ({
      ...a, kind: "output_unavailable", reason: { code: "cleanup.output_no_digest", params: {path: "track.mp3"} },
    }));
    data.delete_allowed = false;
    data.album_ids = [];
    if (!included) Object.assign(data.archive, {allowed:false, album_ids:[], groups:[], token:""});
    await route.fulfill({ response, json: data });
  });
  await page.getByTestId("cleanup-open").click();
  const archive = page.getByRole("radio", { name: /Archive originals/ });
  await expect(archive).toBeEnabled();
  await archive.check();
  const run = page.getByTestId("cleanup-run");
  await expect(run).toBeDisabled();
  await expect(page.getByTestId("cleanup-delete-blocked")).toHaveCount(0);
  await page.getByTestId("cleanup-unverified").getByRole("checkbox").check();
  await expect(run).toBeEnabled();
  await expect(page.getByRole("radio", {name: /Delete source/})).toBeDisabled();
  await page.getByTestId("cleanup-unverified").getByRole("checkbox").uncheck();
  await expect(archive).toBeEnabled();
  await expect(page.getByTestId("cleanup-unverified").getByRole("checkbox")).toBeEnabled();
  await expect(run).toBeDisabled();
});

test("stop a slow cleanup preview, retry and reuse the initial archive plan", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
  const stopped = Promise.withResolvers<string>();
  let key = "";
  let replans = 0;
  page.on("request", r => { if (r.url().endsWith("/cleanup/archive-preview")) replans++; });
  await page.route("**/cleanup/preview/*", route => route.fulfill({ json: { phase: "outputs", done: 1, total: 3 } }));
  await page.route("**/cleanup/preview/*/stop", async route => {
    stopped.resolve(route.request().url().split("/").at(-2)!);
    await route.fulfill({ json: { cancelled: true } });
  });
  await page.route("**/cleanup?include_unverified=*", async route => {
    key = route.request().headers()["x-preview-id"]!;
    await stopped.promise;
    await route.fulfill({ status: 409, json: { detail: "Preview stopped" } });
  }, { times: 1 });
  await page.getByTestId("cleanup-open").click();
  const progress = page.getByTestId("cleanup-preview-progress");
  await expect(progress).toContainText("Verifying exported files");
  await expect(progress).toContainText("1 / 3");
  await progress.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  expect(await stopped.promise).toBe(key);
  await page.getByRole("button", { name: "Retry" }).click();
  await page.getByRole("radio", { name: /Archive originals/ }).check();
  await expect(page.getByTestId("cleanup-run")).toBeEnabled();
  await expect(page.getByTestId("archive-group")).toBeVisible();
  expect(replans).toBe(0);
});

test("delete refuses an extra swapped while confirmation is open", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "delete-review-"));
  const album = path.join(root, "Spectrum");
  fs.cpSync(path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum"), album, { recursive: true });
  const old = path.join(album, "notes.pdf");
  const incoming = path.join(album, "invoice.pdf");
  fs.writeFileSync(old, "notes");
  try {
    await api.openWorkspace(path.basename(root));
    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await page.getByTestId("cleanup-open").click();
    await page.getByRole("radio", { name: /Elimina sorgenti/ }).check();
    await checkMobileThemes(page, async () => {
      const region = page.getByTestId("cleanup-step-albums").getByRole("region");
      await region.focus();
      await expect(region).toBeFocused();
      expect(await region.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    const trigger = page.getByTestId("cleanup-run");
    await trigger.click();
    await expect(page.getByRole("dialog").getByRole("button", { name: "Annulla" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
    await trigger.click();
    await expect(page.getByTestId("cleanup-confirm-count")).toBeVisible();
    await expect(page.getByTestId("cleanup-uncopied")).toContainText("notes.pdf");
    await expect(page.getByTestId("cleanup-delete-confirm")).toContainText("senza una copia identica");
    fs.unlinkSync(old);
    fs.writeFileSync(incoming, "invoice");
    const files = listFiles(album);
    await page.getByTestId("cleanup-confirm-count").fill(String(files.length));
    await page.getByTestId("cleanup-delete-go").click();
    await expect(page.getByText(/I file sono cambiati/).first()).toBeVisible();
    expect(listFiles(album)).toEqual(files);
    expect(fs.readFileSync(incoming, "utf8")).toBe("invoice");
    await page.getByTestId("cleanup-run").click();
    await expect(page.getByTestId("cleanup-confirm-count")).toHaveValue("");
    await page.getByTestId("cleanup-confirm-count").fill(String(files.length));
    await page.getByTestId("cleanup-delete-go").click();
    await expect(page.getByTestId("cleanup-report")).toBeVisible();
    expect(fs.existsSync(album)).toBe(false);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("returning from settings reuses the checks until a manual refresh", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  let requests = 0;
  page.on("request", r => { if (/\/runs\/\d+\/cleanup\?/.test(r.url())) requests++; });
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await page.getByTestId("cleanup-open").click({ timeout: 60_000 });
  const keep = page.getByRole("radio", { name: /Conserva originali/ });
  await keep.check();
  expect(requests).toBe(1);
  await page.goto("/#/settings?tab=albums&section=tags");
  await expect(page.getByTestId("schema-required")).toBeVisible();
  await page.goto("/#/cleanup");
  await expect(keep).toBeChecked();
  const refresh = page.getByTestId("cleanup-recheck");
  await expect(refresh).toBeEnabled();
  expect(requests).toBe(1);
  await refresh.click();
  await expect.poll(() => requests).toBe(2);
  await expect(refresh).toBeEnabled();
  await expect(keep).toBeChecked();
});

test("cleanup groups reused FLAC warnings and keeps long paths behind Details after reload", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  const open = page.getByTestId("cleanup-open");
  await expect(open).toBeVisible({ timeout: 60_000 });
  const folder = "Qobuz/A Wilhelm Scream/[2004] Mute Print [FLAC] [16B-44.1kHz]";
  const path = folder + "/01. Mute Print.flac";
  let checks = 0;
  await page.route("**/runs/*/cleanup?*", async route => {
    const response = await route.fetch();
    const data = await response.json();
    checks++;
    data.albums = Array.from({ length: 36 }, (_, i) => ({
      ...data.albums[0], album_id: i + 1, name: "A Wilhelm Scream — Mute Print", folder, files: 11,
    }));
    data.keep_album_count = data.albums.length;
    data.keep_album_ids = data.albums.map(a => a.album_id);
    data.album_ids = [];
    data.delete_allowed = false;
    data.blocked = data.albums.map(({ album_id, name }) => ({
      album_id, name, kind: "output_unavailable", files: [path],
      export_verified: album_id === 1,
      metadata_losses: [{ path, tags: { ARTIST: 1 }, pictures: { "3": 1 } }],
      reason: { code: album_id === 1 ? "cleanup.verified_metadata" : "cleanup.reused_metadata", params: { path } },
    }));
    await route.fulfill({ response, json: data });
  });
  await open.click();
  const warning = page.getByTestId("cleanup-delete-blocked");
  await expect(warning).toContainText("36 albums");
  await page.reload();
  await expect(warning).toContainText("36 albums");
  const previous = checks;
  await page.getByTestId("cleanup-recheck").click();
  await expect.poll(() => checks).toBeGreaterThan(previous);
  await page.getByRole("radio", { name: /Keep originals/ }).check();
  const table = page.getByTestId("cleanup-albums");
  const header = table.getByRole("columnheader", { name: "Files" });
  expect(await header.evaluate(el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    return range.getClientRects().length;
  })).toBe(1);
  const row = table.getByTestId("cleanup-album-row").first();
  await expect(row.getByText(path, { exact: false })).toBeHidden();
  await row.getByText("Details", { exact: true }).click();
  await expect(row).toContainText("Exported and verified");
  await expect(row).toContainText("Deletion blocked");
  await expect(row).toContainText("ARTIST");
  await expect(row).toContainText("1 missing value");
  await expect(row).toContainText("Front cover");
  const reused = table.getByTestId("cleanup-album-row").nth(1);
  await expect(reused).not.toContainText("Exported and verified");
  await reused.getByText("Details", { exact: true }).click();
  await expect(reused).toContainText("reused from an earlier export");
  await expect(row.getByText(path, { exact: false })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await table.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
});

test("cleanup leaves only set-aside albums and offers to show them or close the workspace", async ({ api, page, state }) => {
  const purchase = path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum");
  const root = fs.mkdtempSync(path.join(state.source, "aside-"));
  try {
    for (const folder of ["Selected", "Other"]) fs.cpSync(purchase, path.join(root, folder), { recursive: true });
    const files = listFiles(root);
    await api.openWorkspace(path.basename(root));
    const [chosen, other] = await api.albums();
    const draftUrl = "/api/albums/" + other!.id + "/normalization";
    const context = await api.json<{ version: string; review_revision: string }>("get", draftUrl);
    await api.json("put", draftUrl, {
      revision: context.review_revision, version: context.version,
      decisions: JSON.stringify({ format: 1, step: 1, reference: "none", choices: {}, credits: [], visited: [0] }),
    });
    const review = await api.json<{ workspace_id: number; groups: { token: string }[] }>("get", "/api/workspace/versions");
    await api.json("post", "/api/workspace/versions", {
      workspace_id: review.workspace_id, action: "choose", token: review.groups[0]!.token, album_id: chosen!.id,
    });
    await api.applyPipeline([chosen!.id]);
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await page.getByTestId("cleanup-open").click();
    await page.getByRole("radio", { name: /Keep originals/ }).check();
    await page.getByTestId("cleanup-run").click();
    await page.getByTestId("cleanup-continue").click();

    const empty = page.getByTestId("only-set-aside");
    await expect(empty).toContainText("1 album");
    await empty.getByRole("button", { name: "Show albums" }).click();
    await expect(page.getByTestId("album-count")).toHaveText("1 album");
    await page.getByTestId("toggle-set-aside").click();
    await page.getByRole("tab", { name: "All tracks" }).click();
    await expect(empty).toContainText("1 album");
    await empty.getByRole("button", { name: "Show albums" }).click();
    await expect(page.getByTestId("album-filter").locator("option")).toHaveCount(2);
    await page.getByTestId("toggle-set-aside").click();
    await empty.getByRole("button", { name: "Close workspace" }).click();
    await expect(page.getByRole("dialog")).toContainText("normalization drafts");
    await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
    await expect(empty).toBeVisible();
    await empty.getByRole("button", { name: "Close workspace" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Close workspace" }).click();
    await expect.poll(async () => (await api.json<{status:string}>("get", "/api/workspace")).status).toBe("empty");
    expect(listFiles(root)).toEqual(files);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test.describe("Keep originals progress", () => {
  test.use({ hasTouch: true, locale: "en-US" });

  test("processing a purchase does not announce a file move", async ({ api, page }) => {
    await api.openWorkspace("Acquisti/HDtracks");
    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    const open = page.getByTestId("cleanup-open");
    await expect(open).toBeVisible({ timeout: 60_000 });
    await open.press("Enter");
    await page.getByRole("radio", { name: /Keep originals/ }).check();
    // Hold the short processing phase long enough to inspect the progress label.
    const job = {
      running: true, run_id: 1, mode: "keep", phase: "processing", current: "",
      albums_total: 1, albums_done: 0, files_total: 2, files_done: 0, album_status: {},
    };
    await page.route("**/api/export/cleanup-job", route => route.fulfill({ json: job }));
    await page.route("**/api/export/runs/*/cleanup", route => route.fulfill({ status: 202, json: job }));
    await page.getByTestId("cleanup-run").tap();
    const progress = page.getByTestId("cleanup-progress");
    await expect(progress).toContainText("Processing");
    await expect(progress).not.toContainText("Moving");
    await checkMobileThemes(page, async () => {
      await expect(progress.getByText("Processing", { exact: true })).toBeVisible();
    });
  });
});
