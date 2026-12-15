import fs from "node:fs";
import path from "node:path";
import type { ExportPlan, ExportProfile, ExportRun } from "../src/api/types";
import { expect, listFiles, test } from "./fixtures";

for (const [lang, label, occupied] of [
  ["en", "Retry failed files", "A file already occupies"],
  ["it", "Riprova i file falliti", "Esiste già un file"],
] as const) {
  test(`retries a failed MP3 from the completed export report (${lang})`, async ({ page, api, state }) => {
    await api.openWorkspace("Acquisti");
    await api.applyPipeline();
    const albums = (await api.albums()).slice(0, 2).map((album) => album.id);
    const workspace = await api.json<{ id: number }>("get", "/api/workspace");
    const [profile] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
    await api.json("put", `/api/export-profiles/${profile!.id}`, {
      ...profile,
      mp3: { ...profile!.mp3, template: "{albumartist}/{album}/{title}/{tracknumber} - {title}.{ext}" },
    });
    await page.addInitScript((language) => localStorage.setItem("flacflow.lang", language), lang);
    const previewResponse = page.waitForResponse("**/api/export/plan");
    const selection = `${workspace.id}:${albums.join(",")}`;
    await page.goto(`/#/export?selection=${encodeURIComponent(selection)}`);
    const plan: ExportPlan = await (await previewResponse).json();
    const item = plan.items.find((row) => row.destination === "mp3")!;
    const target = path.join(state.exportMp3, item.path);
    const directory = path.dirname(target);
    fs.mkdirSync(path.dirname(directory), { recursive: true });
    fs.writeFileSync(directory, "A file occupies the planned parent directory");

    const retry = page.getByRole("button", { name: label, exact: true });
    await expect(retry).toHaveCount(0);
    const start = page.getByTestId("start-export");
    await expect(start).toBeEnabled();
    await start.click();
    const report = page.getByTestId("run-view");
    await expect(report).toHaveAttribute("data-status", "done");
    await expect(report.getByTestId("run-errors")).toContainText(item.path);
    const [original] = await api.json<ExportRun[]>("get", "/api/export/runs");
    expect(original!.totals.error).toBe(1);
    await expect(retry).toBeEnabled();
    fs.unlinkSync(directory);
    fs.mkdirSync(directory);

    const snapshot = () => [state.exportFlac, state.exportMp3].flatMap((base) =>
      listFiles(base).map((file) => path.join(base, file)).filter((file) => file !== target)
        .map((file) => [file, fs.statSync(file).mtimeMs, fs.readFileSync(file)] as const));
    const preserved = snapshot();
    fs.writeFileSync(target, "An existing file");
    await retry.click();
    await expect(report.getByTestId("run-actions").getByRole("alert")).toContainText(occupied);
    expect(fs.readFileSync(target, "utf8")).toBe("An existing file");
    fs.unlinkSync(target);

    const retried = page.waitForResponse(`**/api/export/runs/${original!.id}/retry`);
    await retry.click();
    expect((await retried).status()).toBe(202);
    await expect(report.getByTestId("run-errors")).toHaveCount(0);
    await expect(report).toHaveAttribute("data-status", "done");
    await expect(retry).toHaveCount(0);
    expect(fs.statSync(target).size).toBeGreaterThan(0);
    expect(snapshot()).toEqual(preserved);
  });
}
