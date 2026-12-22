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
  const open = row(first!.id).getByRole("link", { name: "Crediti da verificare" });
  const bulkLabel = "Controlla i crediti di più album insieme";
  for (const theme of ["archivio", "console", "vetro", "default"]) {
    await page.evaluate(id => document.documentElement.setAttribute("data-theme", id), theme);
    await expect(row(first!.id)).toHaveCSS("outline-style", "solid");
    await expect(open).toBeVisible();
  }
  await expect(row(first!.id).getByTestId("workspace-multi-artist")).toHaveText("Più artisti");
  await expect(row(second!.id).getByTestId("workspace-multi-artist")).toHaveCount(0);
  await row(first!.id).getByRole("checkbox").check();
  await expect(row(first!.id)).toHaveCSS("outline-style", "solid");
  const before = await api.json<WorkspaceArtistCredits>("get", url);
  await open.click();

  await expect(page.getByTestId("normalization")).toBeVisible();
  await expect(page).toHaveURL(/review=normalize.*field=artists/);
  const next = page.getByTestId("norm-next");
  if (await page.getByTestId("norm-include-rules").isVisible()) await next.click();
  await next.click();
  await expect(page.getByTestId("norm-filter-check")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("album-credit").filter({hasText: /Marta/}).first()).toBeVisible();
  expect(await api.json<WorkspaceArtistCredits>("get", url)).toEqual(before);
  await page.goto("/#/");
  await expect(open).toBeVisible();
  await page.getByRole("tab", { name: /^Revisione/ }).click();
  await page.getByRole("button", { name: bulkLabel }).click();
  const dialog = page.getByRole("dialog", { name: label });
  await dialog.locator("summary").filter({ hasText: shared }).click();
  const sharedCredit = dialog.locator("details.card").filter({ hasText: shared });
  await expect(sharedCredit.getByText("ALBUMARTIST · ARTIST · 2 tracce")).toBeVisible();
  await sharedCredit.getByText("Brani interessati", { exact: true }).click();
  await expect(sharedCredit.getByRole("listitem").filter({ hasText: first!.name ?? first!.folder_name })).toBeVisible();
  await expect(sharedCredit.getByRole("listitem").filter({ hasText: second!.name ?? second!.folder_name })).toBeVisible();
  const confirm = sharedCredit.getByRole("button", { name: "Conferma la separazione" });
  await expect(confirm).toBeDisabled();
  await sharedCredit.getByRole("checkbox", { name: /«feat\.»/ }).check();
  await expect(sharedCredit.getByTestId("credit-names").getByRole("listitem")).toHaveText(["Marta, Inc.", "Jules"]);
  const submitted = page.waitForRequest((req) => req.method() === "POST" && req.url().endsWith(url));
  await confirm.click();
  expect((await submitted).postDataJSON()).toMatchObject({ original: shared, separators: [3] });
  await expect(dialog.locator("summary").filter({ hasText: shared })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();
  await page.getByRole("tab", { name: /^Per album/ }).click();
  await expect(open).toHaveCount(0);
  await expect(row(first!.id)).toHaveCSS("outline-style", "none");
  await expect(row(second!.id).getByTestId("workspace-multi-artist")).toHaveText("Più artisti");

  await page.getByRole("tab", { name: /^Revisione/ }).click();
  await page.getByRole("button", { name: bulkLabel }).click();
  const credit = dialog.locator("summary").filter({ hasText: band });
  const keep = dialog.getByRole("button", { name: "Mantieni come artista unico" });
  if (!(await keep.isVisible())) await credit.click();
  await keep.click();
  await expect(credit).toHaveCount(0);
  await expect(dialog.getByRole("status")).toHaveText("Hai controllato tutti questi crediti.");
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();
  const remaining = () => api.json<WorkspaceArtistCredits>("get", url).then((review) => review.pending.map((c) => c.original));
  await expect.poll(remaining).not.toContain(band);
  await page.getByRole("button", { name: "Annulla modifica", exact: true }).first().click();
  await expect.poll(remaining).toContain(band);
  expect(await remaining()).not.toContain(shared);
});
