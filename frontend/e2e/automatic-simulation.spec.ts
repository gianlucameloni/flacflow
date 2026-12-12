import { expect, test } from "./fixtures";

test("Workspace shows a read-only automatic mode simulation with a reason when the provider is disabled", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/Bandcamp/Glass Harbor - Tidal Maps");
  await page.goto("/#/");
  const preview = page.waitForRequest("**/api/automatic/simulate");
  await page.getByRole("button", { name: "Simula la modalità automatica…" }).click();
  expect((await preview).method()).toBe("GET");
  const dialog = page.getByTestId("automatic-simulation");
  await expect(dialog).toContainText("Elaborazione manuale");
  await expect(dialog).toContainText("La modalità automatica è disattivata per Bandcamp.");
  await expect(dialog.getByTestId("simulation-album")).toContainText("Tidal Maps");
  await dialog.getByRole("button", { name: "Chiudi" }).click();
  await expect(dialog).toHaveCount(0);
  expect(await api.json("get", "/api/history")).toEqual({ cursor: 0, items: [] });
});
