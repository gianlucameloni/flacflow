import type { WorkspaceArtistCredits } from "../src/api/artistCredits";
import type { AlbumSummary } from "../src/api/types";
import { expect, test } from "./fixtures";

test("reviews a shared Latin artist credit once and remembers a band's punctuation", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const albums = await Promise.all((await api.json<AlbumSummary[]>("get", "/api/albums")).map(async (album) => ({
    ...album,
    ...await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`),
  })));
  const [first, second] = albums.filter((album) => album.tracks.length > 1);
  const shared = "Marta, Inc. feat. Jules";
  const band = "Earth, Wind & Fire";
  const url = "/api/workspace/artist-credits";
  await api.json("post", "/api/tracks/edit", { items: [
    { track_id: first!.tracks[0]!.id, ops: [{ op: "set", key: "ARTIST", values: [shared] }] },
    { track_id: first!.tracks[1]!.id, ops: [{ op: "set", key: "ARTIST", values: ["Ada", "Sam"] }] },
    { track_id: second!.tracks[0]!.id, ops: [{ op: "set", key: "ALBUMARTIST", values: [shared] }] },
    { track_id: second!.tracks[1]!.id, ops: [{ op: "set", key: "ARTIST", values: [band] }] },
  ] });

  await page.goto("/#/");
  const row = (id: number) => page.locator(`tr[data-album-id="${id}"]`);
  const label = "Controlla i crediti degli artisti";
  const open = row(first!.id).getByRole("button", { name: label });
  await expect(row(first!.id).getByTestId("workspace-multi-artist")).toHaveText("Più artisti");
  await expect(row(second!.id).getByTestId("workspace-multi-artist")).toHaveCount(0);
  await open.click();

  const dialog = page.getByRole("dialog", { name: label });
  await expect(dialog.locator("summary").filter({ hasText: shared })).toBeVisible();
  await expect(dialog.getByText("ALBUMARTIST · ARTIST · 2 tracce")).toBeVisible();
  await dialog.getByText("Brani interessati", { exact: true }).click();
  await expect(dialog.getByRole("listitem").filter({ hasText: first!.name ?? first!.folder_name })).toBeVisible();
  await expect(dialog.getByRole("listitem").filter({ hasText: second!.name ?? second!.folder_name })).toBeVisible();
  const confirm = dialog.getByRole("button", { name: "Conferma la separazione" });
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("checkbox", { name: /«feat\.»/ }).check();
  await expect(dialog.getByTestId("credit-names").getByRole("listitem")).toHaveText(["Marta, Inc.", "Jules"]);
  const submitted = page.waitForRequest((req) => req.method() === "POST" && req.url().endsWith(url));
  await confirm.click();
  expect((await submitted).postDataJSON()).toMatchObject({ original: shared, separators: [3] });
  await expect(dialog.getByRole("status")).toHaveText("Hai controllato tutti questi crediti.");
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();
  await expect(open).toHaveCount(0);
  await expect(row(second!.id).getByTestId("workspace-multi-artist")).toHaveText("Più artisti");

  await page.getByRole("tab", { name: /^Revisione/ }).click();
  await page.getByRole("button", { name: label }).click();
  const credit = dialog.locator("summary").filter({ hasText: band });
  const keep = dialog.getByRole("button", { name: "Mantieni come artista unico" });
  if (!(await keep.isVisible())) await credit.click();
  await keep.click();
  await expect(credit).toHaveCount(0);
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();
  const remaining = () => api.json<WorkspaceArtistCredits>("get", url).then((review) => review.pending.map((c) => c.original));
  await expect.poll(remaining).not.toContain(band);
  await page.getByRole("button", { name: "Annulla modifica", exact: true }).first().click();
  await expect.poll(remaining).toContain(band);
  expect(await remaining()).not.toContain(shared);
});
