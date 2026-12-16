import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { AlbumSummary, AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

test("edition comparison shows real measurements, tentative pairs and unresolved tracks", async ({ page, api, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "editions-"));
  const a = [[1, "Shared"], [2, "A title"], [3, "Left only"], [4, "Moved"], [5, "Duplicate"], [6, "Duplicate"]] as const;
  const b = [[1, "Shared"], [2, "B title"], [4, "Right only"], [5, "Moved"], [7, "Duplicate"], [8, "Duplicate"]] as const;
  const create = (album: string, entries: readonly (readonly [number, string])[], gain: number) => {
    const folder = path.join(root, album);
    fs.mkdirSync(folder);
    for (const [n, title] of entries) {
      execFileSync("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
        "-af", `volume=${gain}`, "-ac", "2", "-sample_fmt", "s16", "-metadata", `TITLE=${title}`,
        "-metadata", `ALBUM=${album}`, "-metadata", "ARTIST=Test Artist", "-metadata", `TRACKNUMBER=${n}`,
        path.join(folder, `${n}.flac`)]);
    }
  };
  try {
    create("Edition A", a, 1);
    create("Edition B", b, 0.5);
    await api.openWorkspace(path.basename(root));
    const albums = await api.json<AlbumSummary[]>("get", "/api/albums");
    const left = albums.find((album) => album.name === "Edition A")!;
    const right = albums.find((album) => album.name === "Edition B")!;
    const get = (id: number) => api.json<AlbumTracks>("get", `/api/albums/${id}/tracks`);
    const l = (await get(left.id)).tracks[0]!;
    const r = (await get(right.id)).tracks[0]!;
    await api.json("post", "/api/analysis/run", { track_ids: [l.id, r.id] });
    await expect.poll(async () => (await get(left.id)).tracks[0]?.analysis.status).toBe("done");
    await expect.poll(async () => (await get(right.id)).tracks[0]?.analysis.status).toBe("done");
    const requests: string[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/analysis/run")) requests.push(request.url());
    });
    await page.goto(`/#/album/${left.id}`);
    await page.getByTestId("more-button").click();
    await page.getByTestId("advanced-check").click();
    await page.getByRole("menuitem", { name: "Report qualità album" }).click();
    await page.getByText("Confronta edizioni", { exact: true }).click();
    await page.getByRole("combobox", { name: "Altra edizione dell’album" }).selectOption(String(right.id));
    const result = page.getByTestId("edition-results");
    const table = result.getByRole("table", { name: "Confronto delle edizioni per traccia" });
    await expect(result).toContainText("(1/6)");
    const shared = table.getByRole("row", { name: /Stesso titolo e posizione/ });
    await expect(shared).toContainText("Shared");
    const peak = (await get(right.id)).tracks[0]!.analysis.data!.levels!.true_peak_db!;
    await expect(shared.getByRole("cell").last()).toContainText(`${peak.toFixed(1).replace(".", ",")} dBTP`);
    const tentative = table.getByRole("row", { name: /Solo stessa posizione/ });
    await expect(tentative).toContainText("A title");
    await expect(tentative).toContainText("B title");
    await expect(tentative).toContainText("Non misurato");
    await expect(table.getByRole("row", { name: /Solo stesso titolo/ })).toContainText("Moved");
    await expect(table.getByRole("row", { name: /Senza abbinamento/ })).toHaveCount(6);
    expect(requests).toEqual([]);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
