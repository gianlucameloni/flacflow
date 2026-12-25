import fs from "node:fs";
import path from "node:path";
import { test, expect } from "./fixtures";

test("another browser can review the same export audit", async ({api, page, browser, state}) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.goto("/#/export");
  await page.getByRole("button", {name: "Audit FLAC and MP3 exports"}).click();
  await expect(page.getByTestId("export-audit").getByRole("status")).toHaveText("6 of 6 files checked");
  await page.goto("about:blank");
  const second = await browser.newContext({baseURL: state.baseURL, locale: "en-US", viewport: {width: 390, height: 844}, hasTouch: true});
  try {
    const phone = await second.newPage();
    await phone.goto("/#/tools");
    await phone.getByTestId("recent-audit").first().tap({timeout: 5000});
    await expect(phone.getByTestId("export-audit").getByRole("status")).toHaveText("6 of 6 files checked");
  } finally { await second.close(); }
});

test("open a transfer and a library check on a second device without copying anything", async ({api, page, browser, state}) => {
  const root = path.join(state.exportFlac, "Album");
  fs.cpSync(path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum"), root, {recursive: true});
  const scan = await api.json<{folder_id: number}>("post", "/api/library/folders", {path: root});
  const second = await browser.newContext({baseURL: state.baseURL, locale: "en-US"});
  try {
    await expect.poll(async () => (await api.json<{status: string}>("get", "/api/library/scan")).status).toBe("done");
    await page.addInitScript(folders => {
      localStorage.setItem("flacflow.lang", "en");
      localStorage.setItem("flacflow.playerCopy.profiles", JSON.stringify([{ name: "Player", folders }]));
    }, {source: state.exportFlac, target: state.exportPhone});
    await page.goto("/#/library");
    await page.getByRole("button", {name: "Check indexed files"}).click();
    await expect(page.getByRole("dialog")).toContainText("Files checked · 3");
    await page.goto("/#/tools/player-copy");
    await page.getByLabel("Device profile").selectOption("Player");
    await page.getByRole("button", {name: "Preview transfer"}).click();
    await expect(page.getByTestId("player-copy-preview")).toBeVisible();
    const other = await second.newPage();
    await other.goto("/#/tools");
    await other.getByTestId("recent-library").first().click();
    await expect(other.getByRole("dialog")).toContainText("Files checked · 3");
    await other.keyboard.press("Escape");
    await other.getByTestId("recent-player").first().click();
    await expect(other.getByTestId("player-copy-preview")).toBeVisible();
    await expect(other.getByTestId("player-copy-target")).toHaveText(state.exportPhone);
    await expect(other.getByRole("dialog")).toHaveCount(0);
    expect(fs.readdirSync(state.exportPhone)).toHaveLength(0);
  } finally {
    await second.close();
    await api.json("delete", "/api/library/folders/" + scan.folder_id);
  }
});

test("shared preview links reuse the server checks without sharing confirmations", async ({api, page, browser, state}) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await page.getByTestId("export-step-1").getByRole("checkbox", { name: "MP3", exact: true }).uncheck();
  await expect(page.getByTestId("start-export")).toBeEnabled();
  const second = await browser.newContext({baseURL: state.baseURL, locale: "it-IT"});
  try {
    const other = await second.newPage();
    await other.goto("/#/tools");
    const plan = other.waitForResponse("**/api/export/plan");
    await other.getByTestId("recent-export").first().click();
    expect((await plan).headers()["x-preview-reused"]).toBe("1");
    await expect(other.getByTestId("export-step-1").getByRole("checkbox", {name: "MP3", exact: true})).not.toBeChecked();
    await page.getByTestId("start-export").click();
    await page.getByTestId("cleanup-open").click();
    await expect(page.getByTestId("cleanup-run")).toBeVisible();
    await other.goto("/#/tools");
    const checked = other.waitForResponse("**/cleanup?include_unverified=*");
    await other.getByTestId("recent-cleanup").first().click();
    expect((await checked).headers()["x-preview-reused"]).toBe("1");
    await expect(other.getByTestId("cleanup-run")).toBeVisible();
    await expect(other.getByRole("radio", {name:/Elimina sorgenti/})).not.toBeChecked();
  } finally { await second.close(); }
});

test("the server keeps a comparison after the initiating page leaves", async ({api, page, browser, state}) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.goto("/#/export");
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", {timeout: 30000});
  await page.getByRole("button", {name: "New export", exact: true}).click();
  const started = page.waitForResponse("**/api/export/plan/conflicts?background=true");
  await page.getByRole("button", {name: "Compare existing audio files"}).click();
  expect((await started).status()).toBe(202);
  await page.goto("about:blank");
  const second = await browser.newContext({baseURL: state.baseURL, locale: "en-US"});
  try {
    const other = await second.newPage();
    await other.goto("/#/tools");
    await other.getByTestId("recent-conflicts").first().click();
    await expect(other.getByRole("dialog").getByRole("status")).toHaveText("6 / 6");
    await expect(other.getByRole("dialog").getByRole("listitem")).toHaveCount(6);
  } finally { await second.close(); }
});
