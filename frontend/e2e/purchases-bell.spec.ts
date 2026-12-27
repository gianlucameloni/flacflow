import { expect, test } from "./fixtures";

test("header bell opens the new purchases and opens one from there", async ({ page, api }) => {
  // a workspace is open: the bell lists the purchases but «Apri» waits for the workspace to be closed
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/settings");
  await page.getByTestId("purchases-bell").click();
  const panel = page.getByTestId("purchases-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("purchases-ws-open")).toBeVisible();
  await expect(panel.getByTestId("purchase-open").first()).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();

  // no workspace: «Apri» in the dialog opens the purchase and goes to the Workspace
  await api.closeWorkspace();
  await page.reload();
  await page.getByTestId("purchases-bell").click();
  const item = page.getByTestId("purchases-panel").getByTestId("purchase-item").filter({ hasText: "HDtracks" });
  await item.getByTestId("purchase-open").click();
  await expect(page.getByTestId("purchases-panel")).toBeHidden();
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByRole("button", { name: "Chiudi workspace" })).toBeVisible({ timeout: 30_000 });
});

test("restore only filtered purchases in one request, toggle all and undo", async ({ page, api }) => {
  const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
  const paths = view.items.map(it => it.path);
  expect(paths.length).toBeGreaterThan(1);
  const stateUrl = "/api/purchases/state";
  try {
    await api.json("post", stateUrl, { paths, state: "ignored" });
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const modal = page.getByTestId("purchases-panel");
    await modal.locator("#purchases-tab-ignored").click();
    const all = modal.getByTestId("purchases-select-all");
    const rows = modal.getByTestId("purchase-item");
    await rows.first().getByRole("checkbox").check();
    await expect(all).toHaveJSProperty("indeterminate", true);
    await all.click();
    await expect(all).toBeChecked();
    await expect(rows.locator("input:checked")).toHaveCount(paths.length);
    await all.click();
    await expect(rows.locator("input:checked")).toHaveCount(0);
    await modal.getByTestId("purchases-search").fill("HDtracks");
    await expect(rows).toHaveCount(1);
    await all.check();
    const calls: string[][] = [];
    page.on("request", r => {
      if (new URL(r.url()).pathname === stateUrl) calls.push(r.postDataJSON().paths);
    });
    await modal.getByTestId("purchases-restore").click();
    await expect(rows).toHaveCount(0);
    expect(calls).toEqual([paths.filter(path => path.includes("HDtracks"))]);
    await modal.getByTestId("purchases-undo").click();
    await expect(rows).toHaveCount(1);
    await modal.getByTestId("purchases-search").clear();
    await all.check();
    await modal.getByTestId("purchases-restore").click();
    await expect(rows).toHaveCount(0);
    expect(calls).toHaveLength(2);
    expect(calls[1].sort()).toEqual([...paths].sort());
    await modal.locator("#purchases-tab-inbox").click();
    await expect(rows).toHaveCount(paths.length);
    await expect(modal.getByTestId("purchases-ignore-all")).toHaveCount(0);
  } finally {
    await api.json("post", stateUrl, { paths, state: "inbox" });
  }
});

test("review previous exports, mark a purchase manually and restore it", async ({ api, page }) => {
  const view = await api.json<{ items: { path: string }[] }>("post", "/api/purchases/check");
  const path = view.items[0]!.path;
  try {
    await page.goto("/#/settings");
    await page.getByTestId("purchases-bell").click();
    const modal = page.getByTestId("purchases-panel");
    await modal.getByTestId("purchases-find").click();
    await expect(modal.getByText(/Corrispondenze complete/)).toBeVisible();
    const item = modal.getByRole("checkbox", { name: path, exact: true });
    await item.check();
    await modal.getByTestId("purchases-mark").click();
    const confirm = page.getByRole("dialog", { name: /Segnare come elaborati/ });
    await expect(confirm.getByText(path)).toBeVisible();
    await confirm.getByRole("button", { name: "Segna come elaborati" }).click();
    await expect(item).toHaveCount(0);
    await modal.locator("#purchases-tab-processed").click();
    await expect(item).toBeVisible();
    await item.check();
    await modal.getByTestId("purchases-restore").click();
    await expect(item).toHaveCount(0);
    await modal.locator("#purchases-tab-inbox").click();
    await expect(item).toBeVisible();
  } finally {
    await api.json("post", "/api/purchases/state", { paths: [path], state: "inbox" });
  }
});
