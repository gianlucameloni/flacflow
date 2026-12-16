import { expect, test } from "./fixtures";

test("By album resumes the saved draft first and limits the guide and rules to selected albums", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const [first, second] = await api.albums();
  const url = `/api/albums/${second!.id}/normalization`;
  const base = await api.json<{ version: string; review_revision: string }>("get", url);
  await api.json("put", url, {
    version: base.version, revision: base.review_revision,
    decisions: JSON.stringify({ format: 1, step: 2, reference: "none", choices: {}, credits: [], visited: [] }),
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "Per album" }).click();
  const next = page.getByTestId("workspace-guide-next");
  await expect(next).toContainText("Riprendi 3/6");
  await expect(next).toHaveAttribute("href", new RegExp(`/album/${second!.id}\\?.*review=normalize`));
  const row = page.locator(`tr[data-album-id="${first!.id}"]`);
  await expect(row.getByTestId("workspace-manual-row")).toHaveAttribute("href", new RegExp(`/album/${first!.id}$`));
  await row.getByRole("checkbox").check();
  await expect(next).toHaveAttribute("href", new RegExp(`/album/${first!.id}\\?.*review=normalize`));
  await expect(page.getByTestId("go-export")).toHaveCount(0);
  await page.getByTestId("workspace-guide-menu").press("ArrowDown");
  await expect(page.getByRole("menuitem")).toHaveCount(2);
  const preview = page.waitForRequest("**/api/pipeline/preview");
  await page.getByTestId("run-pipeline").click();
  expect((await preview).postDataJSON().album_ids).toEqual([first!.id]);
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await next.click();
  await expect(page).toHaveURL(new RegExp(`/album/${first!.id}\\?.*review=normalize`));
  expect(await page.evaluate(() => JSON.parse(sessionStorage.getItem("ff-normalize-order")!).ids)).toEqual([first!.id]);
});
