import { type Api, expect, test } from "./fixtures";

async function makeEdits(api: Api) {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const { tracks } = await api.json<{ tracks: { id: number; tags: { TITLE: string[] } }[] }>("get", "/api/tracks");
  const track = tracks[0]!;
  for (const [label, value] of [["First edit", "First title"], ["Second edit", "Second title"]]) {
    await api.json("post", "/api/tracks/edit", {
      label,
      items: [{ track_id: track.id, ops: [{ op: "set", key: "TITLE", values: [value] }] }],
    });
  }
  return track;
}

test("Italian edit timeline shows a diff and undoes two steps as one move", async ({ page, api }) => {
  const track = await makeEdits(api);
  await page.goto("/#/");
  await page.getByRole("button", { name: "Cronologia modifiche" }).click();
  const dialog = page.getByTestId("edit-timeline");
  const latest = dialog.getByTestId("edit-state-2");
  await expect(latest).toHaveAttribute("aria-current", "step");
  await expect(latest).toContainText("Stato attuale");
  await expect(dialog.getByTestId("edit-state-1")).toContainText("Applicata");
  await expect(dialog.getByTestId("timeline-details")).toContainText("First title");
  await expect(dialog.getByTestId("timeline-details")).toContainText("Second title");

  await dialog.getByRole("button", { name: /Inizio della cronologia/ }).click();
  await dialog.getByRole("button", { name: "Annulla 2 modifiche" }).click();
  await expect(latest).toContainText("Da ripetere");
  await expect(dialog.getByTestId("edit-state-0")).toContainText("Stato attuale");
  const { tracks } = await api.json<{ tracks: { id: number; tags: { TITLE: string[] } }[] }>("get", "/api/tracks");
  expect(tracks.find(({ id }) => id === track.id)?.tags.TITLE).toEqual(track.tags.TITLE);
});

test("English edit timeline on the album page can redo the next change", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await makeEdits(api);
  await api.json("post", "/api/workspace/undo");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  const button = page.getByRole("button", { name: "Edit timeline" });
  await button.click();
  const dialog = page.getByTestId("edit-timeline");
  const latest = dialog.getByTestId("edit-state-2");
  await expect(latest).toContainText("Available to redo");
  await latest.click();
  await dialog.getByRole("button", { name: "Redo 1 edit" }).click();
  await expect(latest).toContainText("Current state");
  await page.keyboard.press("Escape");
  await expect(button).toBeFocused();
  await expect(page.getByTestId("track-grid").getByText("Second title")).toBeVisible();
});
