import fs from "node:fs";
import path from "node:path";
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

test("assisted mode opens a prepared purchase for review without applying rules or exporting", async ({ page, api, state }) => {
  const { providers } = await api.json<{ providers: { id: number; name: string; auto: Record<string, unknown> }[] }>("get", "/api/providers");
  const provider = providers.find((row) => row.name === "Bandcamp")!;
  const profiles = await api.json<{ id: number; name: string }[]>("get", "/api/export-profiles");
  const profile = profiles.at(-1)!;
  const rel = "Prepared purchase";
  const folder = path.join(state.source, rel);
  try {
    await api.json("post", "/api/purchases/check");
    await api.json("patch", `/api/providers/${provider.id}`, {
      auto: { enabled: true, assisted: true, export_profile_id: profile.id, allow_warnings: true },
    });
    fs.cpSync(path.join(state.source, "Acquisti/Bandcamp/Glass Harbor - Tidal Maps"), folder, { recursive: true, preserveTimestamps: true });
    const old = new Date(Date.now() - 3_600_000);
    fs.utimesSync(folder, old, old);
    await page.goto("/#/");
    await api.json("post", "/api/purchases/check");
    const handoff = page.getByTestId("assisted-workspace");
    await expect(handoff).toContainText("Acquisto da Bandcamp preparato per la revisione", { timeout: 30_000 });
    expect(await api.json("get", "/api/history")).toEqual({ cursor: 0, items: [] });
    expect(await api.json("get", "/api/export/runs")).toEqual([]);

    await handoff.getByRole("button", { name: "Rivedi la preparazione" }).click();
    const dialog = page.getByTestId("automatic-simulation");
    await expect(dialog).toContainText(profile.name);
    await dialog.getByRole("button", { name: "Chiudi" }).click();
    await page.getByTestId("go-export").click();
    await expect(page.getByTestId("export-step-1").getByRole("combobox").first()).toHaveValue(String(profile.id));
    expect(await api.json("get", "/api/export/runs")).toEqual([]);
  } finally {
    await api.json("patch", `/api/providers/${provider.id}`, { auto: provider.auto });
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
