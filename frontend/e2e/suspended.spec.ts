import { expect, test } from "./fixtures";

test("resume a named workspace after reloading the home page", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/");
  await page.getByRole("button", { name: "Sospendi", exact: true }).click();
  await page.getByLabel("Nome del workspace").fill("Da completare");
  await page.getByRole("button", { name: "Salva e sospendi" }).click();
  await expect(page.getByText("Da completare", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Riprendi", exact: true }).click();
  await expect(page.getByTestId("ws-source")).toContainText("Acquisti");
});
