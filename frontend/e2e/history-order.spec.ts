import type { Locator, Page } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

async function openAlbum(page: Page, api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  const cells = page.locator('[data-cell$=":tag:TITLE"]');
  await expect(cells.first()).toContainText("Opening");
  return cells;
}

async function editTitle(page: Page, cell: Locator, value: string) {
  await cell.dblclick();
  const input = page.getByTestId("cell-editor");
  await input.fill(value);
  await input.press("Enter");
}

async function holdRequest(page: Page, url: RegExp, fail = false) {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const received = page.waitForRequest(url);
  await page.route(url, async (route) => {
    await gate;
    if (fail) await route.fulfill({ status: 409, json: { detail: "Edit refused" } });
    else await route.continue();
  }, { times: 1 });
  return { received, release };
}

test("Undo follows a delayed edit and a new edit follows a delayed Redo", async ({ page, api }) => {
  const cells = await openAlbum(page, api);
  const original = await cells.nth(1).innerText();
  const firstSaved = page.waitForResponse(/\/api\/tracks\/edit$/);
  await editTitle(page, cells.first(), "Prima");
  await firstSaved;

  const edit = await holdRequest(page, /\/api\/tracks\/edit$/);
  await editTitle(page, cells.nth(1), "Seconda");
  await edit.received;
  await expect(cells.nth(1)).toContainText("Seconda");
  const undo = page.waitForResponse(/\/api\/workspace\/undo\b/);
  await page.keyboard.press("Control+z");
  edit.release();
  expect((await undo).ok()).toBe(true);
  await page.reload();
  await expect(cells.first()).toContainText("Prima");
  await expect(cells.nth(1)).toHaveText(original);

  const redo = await holdRequest(page, /\/api\/workspace\/redo\b/);
  await page.keyboard.press("Control+y");
  await redo.received;
  const saved = page.waitForResponse(/\/api\/tracks\/edit$/);
  await editTitle(page, cells.nth(1), "Terza");
  await expect(cells.nth(1)).toContainText("Terza");
  redo.release();
  await saved;
  await page.reload();
  await expect(cells.nth(1)).toContainText("Terza");
  await page.keyboard.press("Control+z");
  await expect(cells.nth(1)).toContainText("Seconda");
});

test("a failed pending edit never undoes the preceding edit", async ({ page, api }) => {
  const cells = await openAlbum(page, api);
  const original = await cells.nth(1).innerText();
  await cells.first().click();
  await page.keyboard.press("Delete");
  await expect(page.getByTestId("toast-action")).toBeVisible();

  const edit = await holdRequest(page, /\/api\/tracks\/edit$/, true);
  await editTitle(page, cells.nth(1), "Refused title");
  await edit.received;
  await expect(page.getByTestId("toast-action")).toHaveCount(0);
  await page.keyboard.press("Control+z");
  edit.release();
  await expect(page.getByTestId("toast").filter({ hasText: "Edit refused" })).toBeVisible();
  await expect(cells.nth(1)).toHaveText(original);
  await page.reload();
  await expect(cells.first().locator('[data-removed="1"]')).toHaveText("Opening");
  expect(await api.json("get", "/api/history")).toMatchObject({ cursor: 1 });
});

test("two same-label removals, paste and a silent edit retire superseded toast actions", async ({ page, api }) => {
  const cells = await openAlbum(page, api);
  const second = await cells.nth(1).innerText();
  const actions = page.getByTestId("toast-action");
  await cells.first().click();
  await page.keyboard.press("Delete");
  await expect(actions).toHaveCount(1);
  await cells.nth(1).click();
  await page.keyboard.press("Delete");
  const removals = page.getByTestId("toast").filter({ hasText: "«TITLE» rimosso" });
  await expect(removals).toHaveCount(2);
  await expect(removals.first().getByTestId("toast-action")).toHaveCount(0);
  await removals.last().getByTestId("toast-action").click();
  await expect(cells.nth(1)).toHaveText(second);
  await expect(cells.first().locator('[data-removed="1"]')).toHaveText("Opening");

  await cells.first().click();
  await page.getByTestId("track-grid").evaluate((grid) => {
    const data = new DataTransfer();
    data.setData("text/plain", "Pasted");
    grid.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: data }));
  });
  await expect(page.getByTestId("toast").filter({ hasText: "Incollato" }).getByTestId("toast-action")).toBeVisible();
  await editTitle(page, cells.nth(1), "Silent edit");
  await expect(actions).toHaveCount(0);
  await expect(cells.first()).toContainText("Pasted");
});

test("a delayed contextual Undo rejects a different branch at the same history position", async ({ page, api }) => {
  const cells = await openAlbum(page, api);
  const second = await cells.nth(1).getAttribute("data-cell");
  await cells.first().click();
  await page.keyboard.press("Delete");
  const undo = await holdRequest(page, /\/api\/workspace\/undo\b/);
  await page.getByTestId("toast-action").click();
  await undo.received;
  await api.json("post", "/api/workspace/undo");
  await api.json("post", "/api/tracks/edit", {
    items: [{ track_id: Number(second!.split(":")[0]), ops: [{ op: "remove", key: "TITLE" }] }],
  });
  const rejected = page.waitForResponse(/\/api\/workspace\/undo\b/);
  undo.release();
  expect((await rejected).status()).toBe(409);
  await expect(page.getByTestId("toast").filter({ hasText: "La cronologia è cambiata" })).toBeVisible();
  expect(await api.json("get", "/api/history")).toMatchObject({ cursor: 1 });
});
