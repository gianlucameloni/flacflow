import { expect, test } from "./fixtures";

test.use({ locale: "en-US" });
test("remove selected albums only after confirmation, then reopen the same purchase", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  const initial = await api.albums();
  await page.goto("/#/");
  const boxes = page.locator("tbody").getByRole("checkbox");
  await expect(boxes).toHaveCount(initial.length);
  await boxes.first().check();
  await page.getByTestId("remove-albums").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(await api.albums()).toHaveLength(initial.length);
  await page.getByTestId("remove-albums").click();
  const confirm = dialog.getByRole("button", { name: "Remove from workspace" });
  await confirm.click();
  await expect(boxes).toHaveCount(initial.length - 1);
  await page.getByTestId("select-all-albums").check();
  await page.getByTestId("remove-albums").click();
  await expect(dialog).toContainText("close the workspace");
  await confirm.click();
  await expect.poll(() => api.json<{ status: string }>("get", "/api/workspace").then((w) => w.status)).toBe("empty");
  await api.openWorkspace("Acquisti");
  expect(await api.albums()).toHaveLength(initial.length);
});
