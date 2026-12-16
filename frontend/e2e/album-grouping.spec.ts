import { expect, test } from "./fixtures";

test("preview tag grouping, apply it, then undo", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", "/api/tracks");
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((track, i) => ({
      track_id: track.id,
      ops: [
        { op: "set", key: "ALBUM", values: [i === 0 ? "Alternate edition" : "Spectrum"] },
        { op: "set", key: "ALBUMARTIST", values: ["Aria Nova"] },
      ],
    })),
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "By album" }).click();
  await expect(page.getByTestId("album-count")).toHaveText("1 album");
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-structure").click();
  await page.getByRole("menuitem", { name: "Group workspace albums…" }).click();
  const dialog = page.getByTestId("album-grouping-dialog");
  await expect(dialog.getByRole("radio", { name: "Original folders" })).toBeChecked();
  await dialog.getByRole("radio", { name: "Album tags within each original folder" }).check();
  const apply = dialog.getByRole("button", { name: "Apply", exact: true });
  await expect(apply).toBeDisabled();
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  const preview = dialog.getByTestId("album-grouping-preview");
  await expect(preview).toContainText("1 album before grouping, 2 albums after");
  await expect(preview).toContainText("Alternate edition");
  await expect(page.getByTestId("album-count")).toHaveText("1 album");
  await apply.click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("album-count")).toHaveText("2 albums");
  await expect(page.getByRole("link", { name: "Alternate edition", exact: true })).toBeVisible();
  await page.getByTitle(/^Undo: Group albums by tags/).click();
  await expect(page.getByTestId("album-count")).toHaveText("1 album");
});
