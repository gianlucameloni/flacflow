import { expect, test } from "./fixtures";

test("lossy-only export of a FLAC purchase explains the Delete block without an override", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  const controls = page.getByTestId("export-step-1");
  await controls.getByRole("checkbox", { name: "FLAC", exact: true }).uncheck();
  await controls.getByRole("checkbox", { name: "MP3", exact: true }).check();
  await page.getByTestId("start-export").click();
  await page.getByTestId("cleanup-open").click({ timeout: 60_000 });
  await expect(page.getByRole("radio", { name: /Elimina sorgenti/ })).toBeDisabled();
  const warning = page.getByTestId("cleanup-delete-blocked");
  await expect(warning).toContainText("Eliminazione bloccata");
  await expect(warning).toContainText(".flac");
  await expect(page.getByTestId("cleanup-noflac")).toHaveCount(0);
  await page.getByRole("radio", { name: /Rimuovi dal workspace/ }).check();
  await expect(page.getByTestId("cleanup-run")).toBeEnabled();
});

test("incompatible lossless-only plan cannot report a successful empty export", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/Amazon");
  await api.applyPipeline();
  await page.goto("/#/export");
  const controls = page.getByTestId("export-step-1");
  await controls.getByRole("checkbox", { name: "FLAC", exact: true }).check();
  await controls.getByRole("checkbox", { name: "MP3", exact: true }).uncheck();
  await expect(page.getByTestId("export-summary")).toContainText("Nessun file audio compatibile");
  await expect(page.getByTestId("start-export")).toBeDisabled();
});
