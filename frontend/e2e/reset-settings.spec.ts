import { expect, test } from "./fixtures";

test("preview, cancel and restore defaults without losing the workspace or local playlists", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await expect.poll(async () => (await api.json<{ busy: boolean }>("get", "/api/settings/busy")).busy).toBe(false);
  const albums = (await api.albums()).map(({ id, album, artist }) => ({ id, album, artist }));  await api.json("put", "/api/settings/general", { cover_min_side: 712 });
  await page.goto("/#/settings?tab=system&section=transfer");
  await page.getByTestId("reset-preview").click();
  await expect(page.getByTestId("import-preview")).toContainText("712");
  await page.getByTestId("reset-confirm").click();
  await page.keyboard.press("Escape");
  const size = async () => (await api.json<{ cover_min_side: number }>("get", "/api/settings/general")).cover_min_side;
  expect(await size()).toBe(712);
  await page.evaluate(() => {
    localStorage.setItem("flacflow.theme", "vetro");
    localStorage.setItem("flacflow.library.playlists", "preserve");
  });
  await page.getByTestId("reset-confirm").click();
  await page.getByRole("dialog").getByRole("button", { name: /Ripristina impostazioni originali/ }).click();
  await expect(page.getByText(/reset-backups\/before-reset-/)).toBeVisible();
  expect(await size()).toBe(500);
  expect((await api.albums()).map(({ id, album, artist }) => ({ id, album, artist }))).toEqual(albums);
  expect(await page.evaluate(() => localStorage.getItem("flacflow.library.playlists"))).toBe("preserve");
  expect(await page.evaluate(() => localStorage.getItem("flacflow.theme"))).toBeNull();
});
