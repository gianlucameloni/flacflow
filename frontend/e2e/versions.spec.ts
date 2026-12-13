import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test("compare two stores, defer, then preview only one copy", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "versions-"));
  try {
    for (const store of ["OTOTOY", "Qobuz/Yuki"]) {
      fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"),
        path.join(root, store, "Night Signals"), { recursive: true });
    }
    await api.openWorkspace(path.basename(root));
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/");
    await page.getByTestId("compare-versions").click();
    const modal = page.getByTestId("version-comparison");
    await expect(modal).toContainText("Same audio MD5s");
    await expect(page.getByTestId("versions-export")).toBeDisabled();
    await page.getByTestId("version-tracks").click();
    await expect(modal.getByText("Same MD5", { exact: true })).toHaveCount(6);
    await modal.getByText("Decide later").click();
    await page.getByTestId("compare-versions").click();
    await modal.getByText("Include all versions").click();
    await expect(modal.getByRole("checkbox", { checked: true })).toHaveCount(2);
    await modal.getByRole("checkbox", { name: /Qobuz/ }).uncheck();
    const plan = page.waitForRequest((r) => r.url().endsWith("/api/export/plan") && r.method() === "POST");
    await page.getByTestId("versions-export").click();
    expect((await plan).postDataJSON().album_ids).toHaveLength(1);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
