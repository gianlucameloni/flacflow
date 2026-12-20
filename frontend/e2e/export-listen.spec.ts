import { expect, listFiles, test } from "./fixtures";

test("listen to MP3 and the lossless plan before committing any output", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  await api.json("post", "/api/tracks/edit", { items: tracks.map((track) => ({
    track_id: track.id, ops: [{ op: "set", key: "SYNCEDLYRICS", values: ["[00:00.00]Preview line"] }],
  })) });
  await page.goto("/#/");
  await page.getByTestId("workspace-play").click();
  await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Pausa");
  await page.goto("/#/export");
  await expect(page.getByTestId("start-export")).toBeEnabled();
  await page.getByTestId("plan-rows").locator("summary").click();
  const buttons = page.getByTestId("listen-export");
  const mp3 = buttons.and(page.getByRole("button", { name: /\.mp3$/i })).first();
  const flac = buttons.and(page.getByRole("button", { name: /\.flac$/i })).first();
  const played = () => page.waitForResponse((r) => r.url().endsWith("/api/export/plan/audio"));
  // The same source can already be in the player. A FLAC preview still has its own title and queue.
  await flac.click();
  await expect(page.getByTestId("player-title")).toContainText(".flac");
  const encoded = played();
  await mp3.click();
  expect((await encoded).headers()["content-type"]).toBe("audio/mpeg");
  await expect(page.getByTestId("player-title")).toContainText(".mp3");
  await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Pausa");
  await mp3.click();
  await page.getByTestId("player-lyrics-open").click();
  await expect(page.getByTestId("player-lyrics")).toContainText("Preview line");
  await page.keyboard.press("Escape");
  await page.getByTestId("player-spectrum-open").click();
  await expect(page.getByTestId("spectrum-plot")).toHaveCount(1);
  await page.getByTestId("spectrum-details").first().hover();
  await page.mouse.move(0,0);
  await page.keyboard.press("Escape");
  const unchanged = played();
  await flac.click();
  expect((await unchanged).status()).toBe(204);
  await expect(page.getByTestId("player-title")).toContainText(".flac");
  await page.getByTestId("player-close").click();
  await expect(page.getByTestId("start-export")).toBeEnabled();
  expect(listFiles(state.exportFlac)).toEqual([]);
  expect(listFiles(state.exportMp3)).toEqual([]);
});
