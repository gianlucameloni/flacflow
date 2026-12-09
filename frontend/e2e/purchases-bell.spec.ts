import { expect, test } from "./fixtures";

test("header bell opens the new purchases and opens one from there", async ({ page, api }) => {
  // a workspace is open: the bell lists the purchases but «Apri» waits for the workspace to be closed
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/settings");
  await page.getByTestId("purchases-bell").click();
  const panel = page.getByTestId("purchases-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("purchases-ws-open")).toBeVisible();
  await expect(panel.getByTestId("purchase-open").first()).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();

  // no workspace: «Apri» in the popover opens the purchase and goes to the Workspace
  await api.closeWorkspace();
  await page.reload();
  await page.getByTestId("purchases-bell").click();
  const item = page.getByTestId("purchases-panel").getByTestId("purchase-item").filter({ hasText: "HDtracks" });
  await item.getByTestId("purchase-open").click();
  await expect(page.getByTestId("purchases-panel")).toBeHidden();
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByRole("button", { name: "Chiudi workspace" })).toBeVisible({ timeout: 30_000 });
});
