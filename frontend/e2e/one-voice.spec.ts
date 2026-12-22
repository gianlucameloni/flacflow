import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

function flac(file: string, script: string) {
  return execFileSync("uv", ["run", "--project", "backend", "python", "-c",
    "import json, sys\nfrom mutagen.flac import FLAC\nf = FLAC(sys.argv[1])\n" + script, file],
    { cwd: path.resolve(import.meta.dirname, "../.."), encoding: "utf8" });
}

test("One Voice keeps the selected JP edition through draft, apply and FLAC export", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "one-voice-"));
  const file = path.join(root, "01 One Voice.flac");
  const settings = "/api/settings/general";
  const { itunes_metadata, edition_markets } = await api.json<{itunes_metadata:boolean; edition_markets:unknown}>("get", settings);
  try {
    fs.copyFileSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac"), file);
    flac(file, [
      "f.clear()",
      "f.update(dict(ALBUMARTIST='Rokudenashi', ARTIST='Rokudenashi', ALBUM='One Voice', TITLE='One Voice', DATE='2021-12-22', TRACKNUMBER='1', TRACKTOTAL='1', DISCNUMBER='1', DISCTOTAL='1', GENRE='Pop'))",
      "f.save()",
    ].join("\n"));
    const original = fs.readFileSync(file);
    await api.json("put", settings, { itunes_metadata: true, edition_markets: { itunes: ["US", "JP"], strict: true } });
    const [profile] = await api.json<{id:number; flac:Record<string,unknown>}[]>("get", "/api/export-profiles");
    await api.json("put", "/api/export-profiles/" + profile!.id, {
      ...profile, flac: { ...profile!.flac, enabled: true, intl_titles: "intl_keep" },
    });
    await api.openWorkspace(path.basename(root));
    const [album] = await api.albums();
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/album/" + album!.id);
    const open = page.getByTestId("normalize-album");
    await open.click();
    const next = page.getByTestId("norm-next");
    await page.getByTestId("norm-lookup").or(page.getByTestId("norm-include-rules")).first().waitFor();
    if (await page.getByTestId("norm-include-rules").isVisible()) await next.click();
    await page.getByTestId("norm-lookup").click();
    await page.getByTestId("norm-candidate").filter({hasText: "ただ声一つ"}).click();
    await next.click();
    await page.getByTestId("norm-edition-continue").click();
    const artist = page.getByTestId("album-credit").first().locator("input.norm-cell-input").first();
    await expect(artist).toHaveValue("ロクデナシ");
    const dialog = page.getByTestId("normalization");
    await page.getByTestId("norm-save").click();
    await expect(dialog).toContainText("Draft saved");
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    await page.reload();
    await open.click();
    await expect(artist).toHaveValue("ロクデナシ");
    await next.click();
    await next.click();
    await next.click();
    await page.getByTestId("norm-confirm-ok").click();
    await expect(dialog.getByRole("button", { name: "Undo changes" })).toBeVisible();
    const body = { profile_id: profile!.id, destinations: ["flac"], album_ids: [album!.id] };
    const plan = await api.json<{token:string}>("post", "/api/export/plan", body);
    const run = await api.json<{id:number}>("post", "/api/export/runs", { ...body, token: plan.token, conflict: null });
    await expect.poll(async () => (await api.json<{status:string}>("get", "/api/export/runs/" + run.id)).status).toBe("done");
    const files = listFiles(state.exportFlac).filter(f => f.endsWith(".flac"));
    expect(files).toHaveLength(1);
    const tags = JSON.parse(flac(path.join(state.exportFlac, files[0]!), "print(json.dumps(dict(f)))"));
    expect(tags).toMatchObject({
      albumartist: ["Rokudenashi"], artist: ["Rokudenashi"], album: ["One Voice"], title: ["One Voice"],
      albumartist_original: ["ロクデナシ"], artist_original: ["ロクデナシ"],
      album_original: ["ただ声一つ - Single"], title_original: ["ただ声一つ"],
    });
    expect(fs.readFileSync(file).equals(original)).toBe(true);
  } finally {
    await api.closeWorkspace();
    await api.json("put", settings, { itunes_metadata, edition_markets });
    fs.rmSync(root, { recursive: true, force: true });
  }
});
