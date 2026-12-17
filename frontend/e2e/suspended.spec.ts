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

test("add another source to an open purchase", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const count = (await api.albums()).length;
  await page.goto("/#/");
  await page.getByRole("button", { name: "Aggiungi sorgente", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Sfoglia" }).first().click();
  await dialog.getByRole("radio", { name: "2026-12 OTOTOY" }).check();
  await dialog.getByRole("button", { name: "Aggiungi al workspace" }).click();
  await expect(dialog).toHaveCount(0);
  expect((await api.albums()).length).toBeGreaterThan(count);
});
