import fs from "node:fs";
import path from "node:path";
import { test, expect } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });

test("compare an indexed folder without a workspace, filter findings and open the destination", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Consistency test");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const folders = page.getByTestId("library-roots");
    await folders.locator("summary").first().click();
    await folders.getByRole("listitem").filter({ hasText: root }).getByRole("link", { name: "Library consistency" }).click();
    await expect(page.getByTestId("check-path")).toHaveText(root);
    const form = page.getByTestId("consistency-form");
    await form.locator("summary").click();
    await expect(form.getByText("Standard · FLAC", { exact: true })).toBeVisible();
    await page.getByTestId("consistency-start").click();
    const report = page.getByTestId("consistency-report");
    await expect(report).toBeVisible();
    await expect(report.getByRole("link", { name: "Download CSV" })).toBeVisible();
    await report.getByRole("searchbox").fill("not-a-track");
    await expect(report.getByTestId("compared-file")).toHaveCount(0);
    await report.getByRole("searchbox").clear();
    await report.getByTestId("compared-file").first().locator("summary").click();
    await checkMobileThemes(page, async () => {
      expect(await report.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await report.getByTestId("compared-file").first().getByRole("link", { name: "Standard · FLAC", exact: true }).first().click();
    await expect(page.getByTestId("advanced-flac")).toHaveAttribute("open", "");
    await page.goBack();
    await expect(report).toBeVisible();
    await report.locator("summary").filter({ hasText: "Rules and settings used" }).click();
    await report.locator('a[href*="section=rules"]').first().click();
    await expect(page.getByTestId("rule-card").filter({ has: page.locator('[aria-expanded="true"]') }).first()).toBeVisible();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
    fs.rmSync(root, { recursive: true });
  }
});
