import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("review two stores, defer, then choose one copy for rules and export", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "versions-"));
  try {
    for (const store of ["OTOTOY", "Qobuz/Yuki"]) {
      fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"),
        path.join(root, store, "Night Signals"), { recursive: true });
    }
    const originals = listFiles(root);
    await api.openWorkspace(path.basename(root));
    const albums = await api.json<{ id: number; folder_rel: string }[]>("get", "/api/albums");
    const qobuz = albums.find((album) => album.folder_rel.includes("Qobuz"))!;
    const ototoy = albums.find((album) => album.folder_rel.includes("OTOTOY"))!;
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/");
    await page.getByTestId("version-badge").first().click();
    const modal = page.getByTestId("version-comparison");
    await expect(modal).toContainText("Same audio MD5s");
    await expect(page.getByTestId("versions-choose")).toBeDisabled();
    await expect(modal.getByRole("rowheader", { name: "ALBUM", exact: true })).toBeVisible();
    await page.getByTestId("version-tracks").click();
    await expect(modal.getByText("Same MD5", { exact: true })).toHaveCount(6);
    await modal.getByText("Decide later").click();
    await page.getByRole("tab", { name: /^Review/ }).click();
    await page.getByTestId("review-versions").getByRole("button", { name: "Compare versions" }).click();
    await modal.getByRole("radio", { name: /Qobuz/ }).check();
    await page.getByTestId("versions-choose").click();
    await expect(page.getByTestId("review-versions")).toHaveCount(0);
    expect(listFiles(root)).toEqual(originals);

    const plan = page.waitForRequest((r) => r.url().endsWith("/api/export/plan") && r.method() === "POST");
    await page.goto("/#/export");
    expect((await plan).postDataJSON().album_ids).toEqual([qobuz.id]);
    await page.goto(`/#/album/${ototoy.id}`);
    await page.getByTestId("album-version-excluded").getByRole("button", { name: "Review this copy again" }).click();
    await page.getByTestId("album-versions").getByRole("button", { name: "Compare versions" }).click();
    await expect(modal.getByRole("radio", { name: /OTOTOY/ })).toBeVisible();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
