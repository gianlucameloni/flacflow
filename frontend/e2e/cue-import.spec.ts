import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("a CUE sheet opens as two tracks and exports without moving the originals", async ({ page, api, state }) => {
  const source = fs.mkdtempSync(path.join(state.source, "Cue session "));
  const image = path.join(source, "image.flac");
  const sheet = path.join(source, "album.cue");
  try {
    execFileSync("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1", "-ac", "2", "-sample_fmt", "s16", image]);
    fs.writeFileSync(sheet, `PERFORMER "CUE Artist"\nTITLE "CUE Album"\nFILE "image.flac" WAVE\n  TRACK 01 AUDIO\n    TITLE "First part"\n    INDEX 01 00:00:00\n  TRACK 02 AUDIO\n    TITLE "Second part"\n    INDEX 01 00:00:25\n`);
    const audio = fs.readFileSync(image);
    const cue = fs.readFileSync(sheet);
    await page.goto("/#/");
    await page.getByRole("tab", { name: "Filesystem" }).click();
    await page.getByRole("button", { name: new RegExp(path.basename(source)) }).click();
    await page.getByTestId("cue-entry").click();
    await page.getByTestId("open-selected").click();
    await expect(page.getByTestId("cue-badge")).toBeVisible();
    await expect(page.getByRole("link", { name: "CUE Album", exact: true })).toBeVisible();
    const [album] = await api.albums();
    const { tracks } = await api.json<{ tracks: { tags: { TITLE: string[] }; duration: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
    expect(tracks.map((t) => t.tags.TITLE[0])).toEqual(["First part", "Second part"]);
    expect(tracks[0]!.duration).toBeCloseTo(1 / 3, 5);
    expect(tracks[1]!.duration).toBeCloseTo(2 / 3, 5);

    await api.applyPipeline();
    await page.goto("/#/export");
    await page.getByTestId("start-export").click();
    await expect(page.getByTestId("cleanup-open")).toBeVisible({ timeout: 60_000 });
    expect(listFiles(state.exportFlac).filter((file) => file.endsWith(".flac"))).toHaveLength(2);
    await page.getByTestId("cleanup-open").click();
    await expect(page.getByTestId("cleanup-cue")).toBeVisible();
    await expect(page.getByRole("radio", { name: /Rimuovi dal workspace/ })).toBeChecked();
    await expect(page.getByRole("radio")).toHaveCount(1);
    const [run] = await api.json<{ id: number }[]>("get", "/api/export/runs");
    const response = await api.req.post(`/api/export/runs/${run!.id}/cleanup`, { data: { mode: "delete" } });
    expect(response.status()).toBe(400);
    expect(await response.text()).toContain("cue.keep_only");
    await api.json("post", `/api/export/runs/${run!.id}/cleanup`, { mode: "keep" });
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/workspace")).status).toBe("empty");
    expect(fs.readFileSync(image)).toEqual(audio);
    expect(fs.readFileSync(sheet)).toEqual(cue);
    expect(fs.readdirSync(path.join(state.root, "config", "staging"))).toEqual([]);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(source, { recursive: true, force: true });
  }
});
