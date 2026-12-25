import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

const TEMPLATE_NEW = "{albumartist|artist}/{album}/{track:02}. {title}";

function mp3Title(file: string): string {
  const out = execFileSync("ffprobe", ["-v", "error", "-show_entries", "format_tags=title", "-of", "default=nw=1:nk=1", file]);
  return out.toString().trim();
}

test("apply structure and tags: fix a tampered MP3 and move to a new template, verified on disk", async ({ page, api, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();

  // export FLAC + MP3 through the API (not under test here)
  const [profile] = await api.json<{ id: number; mp3: Record<string, unknown> }[]>("get", "/api/export-profiles");
  const plan = await api.json<{ token: string }>("post", "/api/export/plan", { profile_id: profile!.id, destinations: ["flac", "mp3"], album_ids: null });
  const run = await api.json<{ id: number }>("post", "/api/export/runs", { profile_id: profile!.id, destinations: ["flac", "mp3"], album_ids: null, token: plan.token, conflict: null });
  await expect
    .poll(async () => (await api.json<{ status: string }>("get", `/api/export/runs/${run.id}`)).status, { timeout: 60_000 })
    .toBe("done");

  const albumDir = path.join(state.exportMp3, "Aria Nova", "[2024] Spectrum");
  const tampered = path.join(albumDir, "01. Prism.mp3");
  expect(fs.existsSync(tampered)).toBe(true);
  expect(mp3Title(tampered)).toBe("Prism");

  // tamper: another title in one MP3 (audio and everything else untouched)
  const tmp = `${tampered}.tmp.mp3`;
  execFileSync("ffmpeg", ["-loglevel", "error", "-y", "-i", tampered, "-map", "0", "-c", "copy", "-map_metadata", "0", "-metadata", "title=Tampered", "-id3v2_version", "3", tmp]);
  fs.renameSync(tmp, tampered);
  expect(mp3Title(tampered)).toBe("Tampered");

  // the MP3 template changes in the profile: the structure of the MP3 folder is now out of date as well
  const original = profile!.mp3;
  await api.json("put", `/api/export-profiles/${profile!.id}`, { ...profile, mp3: { ...original, template: TEMPLATE_NEW } });
  {
    await page.goto("/#/tools");
    await page.getByRole("link", { name: /^Applica struttura e tag/ }).click();
    await expect(page.getByTestId("restructure-profile")).toHaveText(/Standard/);

    // FLAC folder: the FLAC library root; the MP3 folder is prefilled from the profile
    await page.getByTestId("restructure-flac-choose").click();
    const picker = page.getByRole("dialog");
    await expect(picker.getByTestId("picker-path")).toBeVisible();
    // navigate: all roots -> the FLAC root
    await picker.getByRole("button", { name: new RegExp(`${path.basename(state.exportFlac)}$`) }).first().click();
    await picker.getByRole("button", { name: "Scegli questa cartella" }).click();

    await expect(page.getByTestId("restructure-flac-path")).toHaveText(state.exportFlac);
    const mp3Row = page.getByTestId("restructure-derived-mp3");
    await expect(mp3Row).toContainText(state.exportMp3);
    await expect(mp3Row.getByRole("checkbox")).toBeChecked();
    await expect(page.getByTestId("restructure-update-tags")).toBeChecked();
    await page.getByTestId("restructure-apply-structure").check();

    await page.getByTestId("restructure-analyze").click();
    const preview = page.getByTestId("restructure-preview");
    await expect(preview).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("restructure-chip-tags")).toHaveText("1 file da aggiornare nei tag");
    await expect(page.getByTestId("restructure-chip-files")).toHaveText("3 file da spostare");
    await expect(preview).toContainText("Aria Nova — Spectrum");
    await page.reload();
    await page.getByTestId("restructure-resume").click({ timeout: 5000 });
    await expect(preview).toContainText("Aria Nova — Spectrum");
    await expect(page.getByTestId("restructure-flac-path")).toHaveText(state.exportFlac);
    await expect(page.getByTestId("restructure-apply-structure")).toBeChecked();

    await expect(page.getByTestId("restructure-apply")).toBeDisabled();
    await page.getByTestId("resume-select-all").click();
    await page.getByTestId("restructure-apply").click();
    await page.getByRole("dialog").getByRole("button", { name: /^Applica a/ }).click();

    const report = page.getByTestId("restructure-report");
    await expect(report).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("restructure-tags-totals")).toContainText("1");
    await expect(report.getByText("Nessun errore")).toBeVisible();

    // on disk: new structure, tag restored, old folder gone
    const mp3s = listFiles(state.exportMp3).filter((f) => f.endsWith(".mp3"));
    expect(mp3s).toEqual(["Aria Nova/Spectrum/01. Prism.mp3", "Aria Nova/Spectrum/02. Refraction.mp3", "Aria Nova/Spectrum/03. Afterimage.mp3"].sort());
    expect(mp3Title(path.join(state.exportMp3, "Aria Nova/Spectrum/01. Prism.mp3"))).toBe("Prism");
    expect(fs.existsSync(albumDir)).toBe(false);
    // the FLAC export is untouched
    expect(listFiles(state.exportFlac).filter((f) => f.endsWith(".flac"))).toHaveLength(3);
  }
});
