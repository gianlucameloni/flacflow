import { expect, test } from "./fixtures";

test("export preview: a click on a file opens its tags (read-only) in a drawer", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  const first = albums[0]!.id;
  const plan = await api.json<{ token: string }>("post", "/api/pipeline/preview", { album_ids: [first] });
  await api.json("post", "/api/pipeline/apply", { album_ids: [first], token: plan.token });
  await page.goto(`/#/export?only=${first}`);
  await expect(page.getByTestId("plan-header")).toBeVisible();
  await page.getByTestId("plan-rows").locator("summary").click();
  const row = page.getByTestId("plan-row-open").first();
  await expect(row).toBeVisible();
  await row.click();
  const drawer = page.getByTestId("track-tags-drawer");
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId("track-tags-list").locator("[data-tag=TITLE]")).toHaveCount(1);
  await expect(drawer.locator("input, textarea")).toHaveCount(0); // read-only
  await page.getByTestId("track-tags-close").click();
  await expect(drawer).toHaveCount(0);
});
