import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

// DESIGN 18.6: an archive rule sends a provider's originals to its own folder, merging into a folder that already
// exists there; a file that is there already is a conflict, and the Skip policy leaves it in the source.
test("archive rules: a rule archives into an existing folder, Skip keeps the conflicting file", async ({ page, api, state }) => {
  // a provider folder of its own, so no other test depends on what is moved (a copy of the HDtracks sample)
  const provider = path.join(state.source, "E2EProvider");
  const album = path.join(provider, "Aria Nova - Spectrum");
  fs.cpSync(path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum"), album, { recursive: true, preserveTimestamps: true });
  const files = listFiles(album);
  const flacs = files.filter((f) => f.endsWith(".flac"));
  expect(flacs.length).toBeGreaterThan(1);
  const conflict = flacs[0]!;
  const originals = new Map(files.map((f) => [f, fs.readFileSync(path.join(album, f))]));

  // the rule's destination already holds an unrelated file and one of the album's files (other bytes)
  const destination = path.join(state.archive, "E2EProvider");
  const target = path.join(destination, "Aria Nova - Spectrum");
  fs.mkdirSync(target, { recursive: true });
  fs.writeFileSync(path.join(target, "keep.txt"), "mine");
  fs.writeFileSync(path.join(target, conflict), "already here");

  try {
    // the rule, written in Settings > Cleanup > Originals archive
    await page.goto("/#/settings?tab=cleanup&section=archive");
    await page.getByTestId("archive-rule-add").click();
    const rule = page.getByTestId("archive-rule");
    await expect(rule.getByTestId("archive-rule-keep")).toHaveValue("rule_folder"); // new rules keep the path from the rule folder
    await rule.getByTestId("archive-rule-source").fill("E2EProvider");
    await rule.getByTestId("archive-rule-destination").fill(destination);
    // the options say what they give, the example line follows the choice, and a repeated folder is flagged
    const example = rule.getByTestId("archive-rule-example");
    await expect(example).toContainText(`${destination}/Artista/Album`);
    await expect(rule.getByTestId("archive-rule-duplicate")).toHaveCount(0);
    await rule.getByTestId("archive-rule-keep").selectOption("source_root");
    await expect(example).toContainText(`${destination}/E2EProvider/Artista/Album`);
    await expect(rule.getByTestId("archive-rule-duplicate")).toBeVisible();
    await rule.getByTestId("archive-rule-use-rule-folder").click();
    await expect(rule.getByTestId("archive-rule-keep")).toHaveValue("rule_folder");
    await expect(rule.getByTestId("archive-rule-duplicate")).toHaveCount(0);
    await rule.getByTestId("archive-rule-keep").selectOption("artist");
    await expect(example).toContainText(`${destination}/Artista/Album`);    await rule.getByTestId("archive-rule-keep").selectOption("album");
    await expect(example).toContainText(`${destination}/Album`);
    await rule.getByTestId("archive-rule-keep").selectOption("rule_folder");
    await page.getByTestId("unsaved-save").click();
    await expect
      .poll(async () => (await api.json<{ archive_rules: { source: string }[] }>("get", "/api/settings/general")).archive_rules.map((r) => r.source))
      .toEqual(["E2EProvider"]);

    // export the album
    await api.openWorkspace("E2EProvider");
    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 60_000 });

    // the cleanup page: one group, the rule's, with an albums table and the conflict listed
    await page.getByTestId("cleanup-open").click();
    await expect(page).toHaveURL(/#\/cleanup$/);
    // the link next to the archive option opens Settings › Cleanup › Originals archive (no localStorage trick any more)
    await page.getByTestId("cleanup-archive-rules-link").click();
    await expect(page.getByTestId("settings-content")).toHaveAttribute("data-section", "cleanup#archive");
    await expect(page.getByTestId("archive-rules")).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(/#\/cleanup$/);
    const cleanup = page.getByTestId("cleanup-page");
    await cleanup.getByRole("radio", { name: /Archivia originali/ }).check();
    const group = cleanup.getByTestId("archive-group");
    await expect(group).toHaveCount(1);
    await expect(group).toContainText("E2EProvider");
    await expect(group.getByTestId("archive-group-destination")).toHaveText(destination);
    await expect(group.getByTestId("archive-example")).toContainText(target);
    // the table: one row per album, with where it comes from and its full destination
    await expect(group.getByTestId("archive-group-table")).toBeVisible();
    await expect(group.getByTestId("archive-album-row")).toHaveCount(1);
    await expect(group.getByTestId("archive-row-from")).toHaveText("E2EProvider/Aria Nova - Spectrum");
    await expect(group.getByTestId("archive-row-to")).toHaveText(target);
    // the whole path from the source root would repeat the destination's last folder: a hint with a one-click fix
    await expect(group.getByTestId("archive-duplicate-segment")).toHaveCount(0);
    await group.getByTestId("archive-keep-from").selectOption("source_root");
    await expect(group.getByTestId("archive-duplicate-segment")).toBeVisible();
    await expect(group.getByTestId("archive-row-to")).toHaveText(path.join(destination, "E2EProvider", "Aria Nova - Spectrum"));
    await group.getByTestId("archive-use-rule-folder").click();
    await expect(group.getByTestId("archive-keep-from")).toHaveValue("rule_folder");
    await expect(group.getByTestId("archive-duplicate-segment")).toHaveCount(0);
    await expect(group.getByTestId("archive-row-to")).toHaveText(target);
    await expect(cleanup.getByTestId("archive-conflicts")).toContainText(conflict);
    await cleanup.getByTestId("archive-policy-skip").check();
    await cleanup.getByTestId("cleanup-run").click();
    // a background job: progress while it runs, then the report
    await expect(page.getByTestId("cleanup-progress").or(page.getByTestId("cleanup-report")).first()).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("cleanup-report")).toBeVisible({ timeout: 60_000 });

    // on disk: merged into the existing folder, existing files untouched, the conflicting file left in the source
    await expect.poll(() => listFiles(target).length).toBe(files.length - 1 + 2); // + keep.txt, and the conflicting file is there
    expect(fs.readFileSync(path.join(target, "keep.txt"), "utf8")).toBe("mine");
    expect(fs.readFileSync(path.join(target, conflict), "utf8")).toBe("already here");
    for (const [f, bytes] of originals) {
      if (f === conflict) continue;
      expect(fs.readFileSync(path.join(target, f)).equals(bytes), f).toBe(true);
    }
    expect(listFiles(album)).toEqual([conflict]);
    expect(fs.readFileSync(path.join(album, conflict)).equals(originals.get(conflict)!)).toBe(true);
    expect(fs.existsSync(provider)).toBe(true); // a top-level folder of the source is never pruned
  } finally {
    await api.json("put", "/api/settings/general", { archive_rules: [] });
    fs.rmSync(provider, { recursive: true, force: true });
    fs.rmSync(destination, { recursive: true, force: true });
  }
});

test("archive preview keeps the parent folder even when the artist tag differs", async ({ page, api, state }) => {
  const root = path.join(state.source, "ArtistPreview");
  const album = path.join(root, "Qobuz", "2Pac", "Album");
  fs.cpSync(path.join(state.source, "Acquisti", "HDtracks", "Aria Nova - Spectrum"), album, { recursive: true });
  try {
    await api.openWorkspace("ArtistPreview");
    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 60_000 });
    await page.getByTestId("cleanup-open").click();
    await page.getByRole("radio", { name: /Archivia originali/ }).check();
    await page.getByTestId("archive-keep-from").selectOption("artist");
    const target = path.join(state.archive, "2Pac", "Album");
    await expect(page.getByTestId("archive-example")).toContainText(target);
    await expect(page.getByTestId("archive-row-to")).toHaveText(target);
    expect(fs.existsSync(album)).toBe(true);
    expect(fs.existsSync(target)).toBe(false);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
