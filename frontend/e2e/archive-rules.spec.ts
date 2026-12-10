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
  const destination = path.join(state.archive, "E2E rule");
  const target = path.join(destination, "Aria Nova - Spectrum");
  fs.mkdirSync(target, { recursive: true });
  fs.writeFileSync(path.join(target, "keep.txt"), "mine");
  fs.writeFileSync(path.join(target, conflict), "already here");

  try {
    // the rule, written in Settings > General
    await page.goto("/#/settings?tab=general");
    await page.getByTestId("archive-rule-add").click();
    const rule = page.getByTestId("archive-rule");
    await rule.getByTestId("archive-rule-source").fill("E2EProvider");
    await rule.getByTestId("archive-rule-destination").fill(destination);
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

    // the cleanup preview: one group, the rule's, with the conflict listed
    await page.getByTestId("cleanup-open").click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("radio", { name: /Archivia originali/ }).check();
    const group = dialog.getByTestId("archive-group");
    await expect(group).toHaveCount(1);
    await expect(group).toContainText("E2EProvider");
    await expect(group.getByTestId("archive-group-destination")).toHaveText(destination);
    await expect(group.getByTestId("archive-example")).toContainText(target);
    await expect(dialog.getByTestId("archive-conflicts")).toContainText(conflict);
    await dialog.getByTestId("archive-policy-skip").check();
    await dialog.getByRole("button", { name: "Archivia originali", exact: true }).click();
    await expect(dialog).toBeHidden();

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
