import fs from "node:fs";
import path from "node:path";
import { type Api, expect, listFiles, test } from "./fixtures";

async function prepareAlbum(api: Api) {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
}

test("the preview counts audio writes and skips separately from accessory conflicts", async ({ page, api, state }) => {
  const [profile] = await api.json<{ id: number; flac: Record<string, unknown> }[]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile!.id}`, { ...profile, flac: { ...profile!.flac, manifest: true } });
  await prepareAlbum(api);

  await page.goto("/#/export");
  const workload = page.getByTestId("plan-workload");
  const start = page.getByTestId("start-export");
  const run = page.getByTestId("run-view");
  await expect(workload).toHaveText("6 file audio previsti · 6 file da scrivere");
  const archive = page.getByTestId("preview-flac");
  await expect(archive).toContainText("Nuovi 3");
  await expect(page.getByTestId("plan-bases")).toContainText("flacflow.json");
  await expect(page.getByTestId("plan-rows").getByRole("heading", { level: 3 })).toContainText("(7)");
  await start.click();
  await expect(run).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  await page.getByRole("button", { name: "Nuovo export" }).click();

  const conflicts = page.getByTestId("plan-conflicts");
  await expect(conflicts).toContainText("1 file accessorio già presente");
  await expect(workload).toHaveText("6 file audio previsti · 0 file da scrivere · 6 da saltare");
  await expect(archive).toContainText("Da saltare 3");
  await expect(archive).toContainText("Da saltare 1");
  await conflicts.getByRole("button", { name: "Confronta i file audio esistenti" }).click();
  await expect(conflicts.getByRole("status").filter({ hasText: "6 / 6" })).toBeVisible();
  await expect(conflicts.getByText("Audio, tag e copertina coincidono", { exact: false }).first()).toBeVisible();
  await conflicts.getByRole("radio", { name: "Sovrascrivi" }).check();
  await expect(workload).toHaveText("6 file audio previsti · 6 file da scrivere");
  await expect(archive).toContainText("Da sostituire 3");
  await expect(archive).toContainText("Da sostituire 1");
  await start.click();
  await expect(page.getByRole("dialog").getByRole("button", { name: "Sovrascrivi ed esporta" })).toBeVisible();
  await page.keyboard.press("Escape");
  await conflicts.getByRole("radio", { name: "Salta i file esistenti" }).check();

  const flac = listFiles(state.exportFlac).find((file) => file.endsWith(".flac"));
  const target = path.join(state.exportFlac, flac!);
  const data = fs.readFileSync(target);
  fs.unlinkSync(target);
  await page.getByTestId("recompute").click();
  await expect(workload).toHaveText("6 file audio previsti · 1 file da scrivere · 5 da saltare");
  await expect(conflicts).toContainText("1 file accessorio già presente");

  fs.writeFileSync(target, data);
  await page.getByTestId("recompute").click();
  await expect(workload).toHaveText("6 file audio previsti · 0 file da scrivere · 6 da saltare");
  await start.click();
  await expect(run).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  await expect(run.getByTestId("run-no-writes")).toHaveText("Nessun file scritto");
});

test("failed export previews stay visible and require a successful retry", async ({ page, api }) => {
  await prepareAlbum(api);
  let fail = true;
  await page.route("**/api/export/plan", (route) => fail ? route.abort("failed") : route.continue());

  await page.goto("/#/export");
  const start = page.getByTestId("start-export");
  const error = page.getByTestId("plan-failed");
  const recompute = page.getByTestId("recompute");
  await expect(error).toContainText("Impossibile calcolare l’anteprima");
  await expect(recompute).toHaveText("Riprova");
  await expect(page.getByTestId("plan-computing")).toHaveCount(0);
  await expect(page.getByTestId("plan-previous")).toHaveCount(0);
  await expect(start).toBeDisabled();

  fail = false;
  await recompute.click();
  await expect(start).toBeEnabled();
  await expect(error).toHaveCount(0);

  fail = true;
  await recompute.click();
  await expect(error).toBeVisible();
  await expect(page.getByTestId("plan-previous")).toBeVisible();
  await expect(page.getByTestId("plan-header")).toHaveCount(0);
  await expect(start).toBeDisabled();

  fail = false;
  await recompute.click();
  await expect(start).toBeEnabled();
  await expect(page.getByTestId("plan-previous")).toHaveCount(0);
  await expect(error).toHaveCount(0);
});

test("a late preview failure cannot replace the preview for a different selection", async ({ page, api }) => {
  await prepareAlbum(api);
  let release = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  let requests = 0;
  await page.route("**/api/export/plan", async (route) => {
    if (++requests === 1) {
      await pending;
      await route.abort("failed");
    } else await route.continue();
  });

  try {
    const initialRequest = page.waitForRequest("**/api/export/plan");
    await page.goto("/#/export");
    const original = await initialRequest;
    await expect(page.getByTestId("plan-computing")).toBeVisible();
    await page.getByTestId("export-step-1").getByRole("checkbox", { name: "MP3", exact: true }).uncheck();
    await expect(page.getByTestId("plan-workload")).toHaveText("3 file audio previsti · 3 file da scrivere");
    const aborted = page.waitForEvent("requestfailed", (request) => request === original);
    release();
    await aborted;
    await expect(page.getByTestId("start-export")).toBeEnabled();
    await expect(page.getByTestId("plan-failed")).toHaveCount(0);
    await expect(page.getByTestId("plan-workload")).toHaveText("3 file audio previsti · 3 file da scrivere");
  } finally {
    release();
  }
});

test("album folder suffixes preview the effective path and survive a reload", async ({ page, api, state }) => {
  await prepareAlbum(api);
  await page.goto("/#/export");
  const start = page.getByTestId("start-export");
  await expect(start).toBeEnabled();

  const edit = page.getByTestId("edit-album-folder");
  await edit.click();
  const dialog = page.getByTestId("album-folder-suffix");
  const suffix = dialog.getByRole("textbox");
  await dialog.getByRole("button", { name: "Risoluzione sorgente" }).click();
  await expect(suffix).toHaveValue("[{bitdepth} bit {samplerate} Hz]");
  await dialog.getByRole("button", { name: "Applica" }).click();
  const folders = page.getByTestId("edition-folders");
  await expect(folders).toContainText("[24 bit 96000 Hz]");

  await edit.click();
  await suffix.fill("[Collector's edition]");
  await dialog.getByRole("button", { name: "Applica" }).click();
  await expect(folders).toContainText("[Collector's edition]");
  await page.reload();
  await expect(folders).toContainText("[Collector's edition]");
  await start.click();
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  expect(listFiles(state.exportFlac).filter((file) => file.endsWith(".flac"))).toHaveLength(3);
  expect(listFiles(state.exportFlac).every((file) => file.includes("[Collector's edition]"))).toBe(true);
});

test("compare purchases, identify the store and resolve the shared folder", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "purchases-"));
  try {
    for (const store of ["OTOTOY", "Qobuz/Yuki"]) {
      fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"),
        path.join(root, store, "Night Signals"), { recursive: true });
    }
    await api.openWorkspace(path.basename(root));
    await page.goto("/#/");
    await page.getByTestId("compare-versions").click();
    await page.getByText("Mantieni come album separati").click();
    await expect(page.getByTestId("version-comparison")).toHaveCount(0);
    await api.applyPipeline();
    await page.goto("/#/export");
    const start = page.getByTestId("start-export");
    await expect(page.getByText(/Usa «Nome cartella»/).first()).toBeVisible();
    await expect(start).toBeDisabled();
    await expect(page.getByTestId("export-album-row").filter({ hasText: "Qobuz/Yuki" })).toHaveCount(1);
    await page.getByRole("button", { name: /Nome cartella.*Qobuz/ }).click();
    const dialog = page.getByTestId("album-folder-suffix");
    await dialog.getByRole("textbox").fill("[Qobuz]");
    await dialog.getByRole("button", { name: "Applica" }).click();
    await expect(page.getByTestId("edition-folders")).toContainText("[Qobuz]");
    await expect(start).toBeEnabled();
    await start.click();
    await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 30_000 });
    const files = listFiles(state.exportFlac).filter((file) => file.endsWith(".flac"));
    expect(files).toHaveLength(12);
    expect(files.filter((file) => file.includes("[Qobuz]"))).toHaveLength(6);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("skipping a FLAC missing a pending tag keeps deletion disabled", async ({ api, page }) => {
  const [profile] = await api.json<{ id: number; mp3: Record<string, unknown> }[]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile!.id}`, { ...profile, mp3: { ...profile!.mp3, enabled: false } });
  await prepareAlbum(api);
  await page.goto("/#/export");
  const start = page.getByTestId("start-export");
  await start.click();
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 30_000 });

  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("patch", "/api/tracks/tags", {
    track_ids: [tracks[0]!.id], ops: [{ op: "set", key: "COMMENT", values: ["Only in workspace"] }],
  });
  await page.getByRole("button", { name: "Nuovo export" }).click();
  const conflicts = page.getByTestId("plan-conflicts");
  await conflicts.getByRole("button", { name: "Confronta i file audio esistenti" }).click();
  await expect(conflicts).toContainText("COMMENT");
  await conflicts.getByRole("radio", { name: "Salta i file esistenti" }).check();
  await start.click();
  await expect(page.getByTestId("run-no-writes")).toBeVisible();
  await page.getByTestId("cleanup-open").click();
  await expect(page.getByRole("radio", { name: /Elimina sorgenti/ })).toBeDisabled();
  await expect(page.getByTestId("cleanup-delete-blocked")).toContainText("tag e immagini");
});

test("album bars show each outcome while the export is still running", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const albums = ["Complete", "Encoding", "Failed", "Stopped"].map((name, i) => ({
    name, album_id: i + 1, total: 10, done: i === 1 ? 8 : 10,
    verified: [10, 8, 9, 9][i], written: 0, skipped: 0, error: 0,
    verify_failed: Number(i === 2), cancelled: Number(i === 3),
  }));
  const run = {
    id: 1, profile_name: "Standard", status: "running", destinations: ["flac", "mp3"],
    totals: { total: 40, done: 38, pending: 1, running: 1, verified: 36, skipped: 0, written: 0, error: 0, verify_failed: 1, cancelled: 1 },
    albums, current: [], by_destination: {}, eta_seconds: null,
  };
  await page.route("**/api/export/runs", route => route.fulfill({ json: [run] }));
  await page.route("**/api/export/runs/1", route => route.fulfill({ json: run }));
  await page.goto("/#/export");
  const bars = page.getByTestId("run-albums").getByRole("progressbar");
  await expect(bars).toHaveCount(4);
  for (const [i, color] of ["green", "indigo", "red", "amber"].entries()) {
    await expect(bars.nth(i).locator("div")).toHaveClass(new RegExp(`bg-${color}-`));
  }
});

test.describe("previous export folders", () => {
  test.use({ hasTouch: true });
  test("one expandable warning per destination lists the affected paths", async ({ page, api }) => {
    await prepareAlbum(api);
    const old = "/export/flac/[2022] Suzume";
    const next = old + " (Motion Picture Soundtrack)";
    const files = Array.from({ length: 29 }, (_, i) => ({ old: old + "/" + i + ".flac", new: next + "/" + i + ".flac" }));
    await page.route("**/api/export/plan", async route => {
      const response = await route.fetch();
      const plan = await response.json();
      plan.warnings.push({ code: "plan.previous_intl_path", params: { destination: "FLAC", n: files.length, old, new: next, files } });
      plan.warning_tiers.push("decision");
      await route.fulfill({ response, json: plan });
    });
    await page.goto("/#/export");
    const warning = page.getByTestId("plan-warnings").locator("details");
    const summary = warning.locator("summary");
    await expect(summary).toContainText("FLAC");
    await expect(summary).toContainText("29");
    await expect(summary).toContainText(next);
    for (const theme of ["default", "default", "archivio", "console", "vetro"].entries()) {
      await page.emulateMedia({ colorScheme: theme[0] === 1 ? "dark" : "light" });
      await page.evaluate(id => document.documentElement.dataset.theme = id, theme[1]);
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: 900 });
        if (width === 390) await summary.tap();
        else await summary.click();
        await expect(warning.locator("li")).toHaveCount(29);
        await expect(warning.locator("li").last()).toBeVisible();
        expect(await warning.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
        await summary.focus();
        await page.keyboard.press("Enter");
        await expect(warning.locator("li").first()).toBeHidden();
      }
    }
  });
});

test("destination counts open only matching files and preserve the export scope", async ({ api, page }) => {
  const [profile] = await api.json<{ id: number; flac: Record<string, unknown> }[]>("get", "/api/export-profiles");
  await api.json("put", `/api/export-profiles/${profile!.id}`, { ...profile, flac: { ...profile!.flac, cover_jpg: true } });
  await prepareAlbum(api);
  let plans = 0;
  page.on("request", r => { if (r.url().endsWith("/api/export/plan")) plans++; });
  await page.goto("/#/export");
  const details = page.getByTestId("plan-rows");
  await expect(details.getByTestId("plan-size")).toHaveText("1 album · 3 tracce");
  await expect(details.getByTestId("preview-results")).toHaveCount(0);
  await expect(details.getByRole("button", { name: "Tutti 7", exact: true })).toHaveCount(0);
  await expect(details.getByTestId("plan-output")).toHaveCount(7);
  const search = details.getByRole("textbox");
  await search.fill("not-a-match");
  const flac = page.getByTestId("preview-flac");
  await flac.getByRole("button", { name: /Audio · Nuovi \(3\)/ }).press("Enter");
  await expect(page.getByTestId("preview-results")).toBeFocused();
  await expect(search).toHaveValue("");
  await expect(details.getByTestId("plan-line")).toHaveCount(3);
  await details.getByRole("radio", { name: "Cartelle" }).click();
  await expect(details.getByTestId("tree-file")).toHaveCount(3);
  await flac.getByRole("button", { name: /Accessori/ }).click();
  await expect(details.getByTestId("tree-file")).toHaveCount(1);
  await details.getByRole("button", { name: "Mostra tutto", exact: true }).click();
  await expect(details.getByTestId("tree-file")).toHaveCount(7);
  await expect(page.getByTestId("plan-workload")).toContainText("6 file audio previsti");
  expect(plans).toBe(1);
});

test("a missing path stays visible in the tree and does not clear a block", async ({ api, page }) => {
  await prepareAlbum(api);
  await page.route("**/api/export/plan", async route => {
    const response = await route.fetch();
    const json = await response.json();
    Object.assign(json.items[0], { path: "", errors: ["Missing title"] });
    await route.fulfill({ response, json: { ...json, ok: false, error_count: 1, tiers: { ...json.tiers, block: 1 } } });
  });
  await page.goto("/#/export");
  const details = page.getByTestId("plan-rows");
  await details.getByRole("radio", { name: "Cartelle" }).click();
  await expect(details.locator("summary").filter({ hasText: "Senza percorso" })).toBeVisible();
  await expect(details.getByTestId("tree-file").filter({ hasText: "Missing title" })).toHaveCount(1);
  await details.getByRole("textbox").fill("no-such-file");
  await expect(page.getByTestId("start-export")).toBeDisabled();
});

test("source resolution labels persist per destination", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/settings?tab=export&section=profiles");
  const mode = page.getByTestId("edition-mode-flac");
  await expect(mode).toHaveValue("off");
  await mode.selectOption("compact");
  const mastering = page.getByTestId("edition_mastering-flac");
  await mastering.check();
  await page.getByTestId("edition_omit_standard-flac").check();
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await page.reload();
  await expect(mode).toHaveValue("compact");
  await expect(mastering).toBeChecked();
  await expect(page.getByTestId("edition_omit_standard-flac")).toBeChecked();
  await expect(page.getByTestId("edition-mode-mp3")).toHaveValue("off");
  await page.goto("/#/export");
  await expect(page.getByTestId("edition-folders")).toContainText("kHz]");
});
