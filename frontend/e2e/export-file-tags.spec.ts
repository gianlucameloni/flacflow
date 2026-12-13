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

test("the planned folder tree opens details of a selected track", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("plan-rows").locator("summary").click();
  await page.getByText("Albero cartelle", { exact: true }).click();
  const tree = page.getByTestId("export-tree");
  const file = tree.getByTestId("tree-file").filter({ hasText: /\.flac$/i }).first();
  await file.evaluate(node => {
    for (let parent = node.parentElement; parent; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) parent.open = true;
    }
  });
  await file.click();
  await expect(tree.getByTestId("tree-details")).toContainText((await file.textContent())!);
  const details = tree.getByTestId("tree-details");
  await expect(details.getByRole("button", { name: /Ascolta in anteprima FLAC/ })).toBeVisible();
  await details.getByRole("button", { name: "Mostra i tag di questo file" }).click();
  await expect(page.getByTestId("track-tags-drawer")).toBeVisible();
});
