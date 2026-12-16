import { expect, test } from "./fixtures";

test("Library genre suggestions change just matching values and undo in one step", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const read = async () => (await api.json<{ tracks: { id: number; tags: Record<string, string[]> }[] }>(
    "get", `/api/albums/${album!.id}/tracks`,
  )).tracks;
  const tracks = await read();
  const before = tracks.map((_, i) => i === 0 ? ["Hip Hop", "Pop/Rock"] : i === 1 ? ["Hip Hop", "Hip-Hop"] : ["New Genre"]);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((track, i) => ({ track_id: track.id, ops: [{ op: "set", key: "GENRE", values: before[i] }] })),
  });
  await page.route("**/api/library/genres", route => route.fulfill({ json: [
    { value: "Hip-Hop", albums: 12 }, { value: "Hip Hop", albums: 2 }, { value: "Pop Rock", albums: 4 },
  ] }));
  await page.goto(`/#/album/${album!.id}`);
  const suggestion = page.getByTestId("field-GENRE").getByRole("button", { name: /in libreria/ });
  await expect(suggestion).toHaveText("Usa Hip Hop → Hip-Hop su 2 tracce · 12 album in libreria");
  await suggestion.click();
  const values = async () => (await read()).map(track => track.tags.GENRE);
  await expect.poll(values).toEqual([["Hip-Hop", "Pop/Rock"], ["Hip-Hop"], ...before.slice(2)]);
  await expect(suggestion).toHaveCount(0);
  await page.getByTestId("toast-action").click();
  await expect.poll(values).toEqual(before);
});
