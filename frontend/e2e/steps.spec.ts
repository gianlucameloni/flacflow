import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

// DESIGN 18.4: one "Workspace" nav item, with the steps (albums and tags -> export -> cleanup) inside the pages.
test("steps: one Workspace nav item, in-page steps, export history under Tools", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const nav = page.getByRole("navigation", { name: "Principale" });
  const workspaceLink = nav.getByRole("link", { name: /^Workspace/ });
  const steps = page.getByTestId("flow-steps");
  const step = (id: string) => page.getByTestId(`flow-step-${id}`);

  // the Workspace item is active on the Album page; there is no Export item any more
  await page.goto(`/#/album/${album!.id}`);
  await expect(workspaceLink).toHaveAttribute("aria-current", "page");
  await expect(nav.getByRole("link", { name: /^Export/ })).toHaveCount(0);
  await expect(steps).toBeVisible();
  await expect(step("albums").getByRole("link")).toHaveAttribute("aria-current", "step");
  await expect(page.getByTestId("nav-badge-workspace")).toContainText("1");

  // before an export: step 3 is greyed out, not a link, with the reason as tooltip
  await expect(step("cleanup")).toHaveAttribute("data-state", "unavailable");
  await expect(step("cleanup").getByRole("link")).toHaveCount(0);
  await expect(step("cleanup").locator("[aria-disabled=true]")).toHaveAttribute("title", "Disponibile dopo un export riuscito");

  // nothing to clean yet: the Cleanup page says so and points to Export
  await page.goto("/#/cleanup");
  await expect(page.getByTestId("cleanup-unavailable")).toBeVisible();
  await expect(page.getByTestId("cleanup-unavailable").getByRole("link")).toHaveAttribute("href", /#\/export$/);

  // the Export page: Workspace item still active, step 2 current, sections without numbers
  await page.goto("/#/export");
  await expect(workspaceLink).toHaveAttribute("aria-current", "page");
  await expect(step("export").getByRole("link")).toHaveAttribute("aria-current", "step");
  await expect(page.getByTestId("export-step-1")).toBeVisible();
  await page.getByTestId("start-export").click();
  await expect(page.getByTestId("run-view")).toHaveAttribute("data-status", "done", { timeout: 60_000 });

  // after the export: step 3 is a link and the badge says that the cleanup is pending
  await expect(step("cleanup").getByRole("link")).toBeVisible();
  await expect(page.getByTestId("nav-badge-workspace")).toContainText("Pulizia da fare");

  const library = nav.getByRole("link", { name: "Libreria" });
  await library.click();
  await expect(workspaceLink).toHaveAttribute("href", /#\/cleanup$/);
  await workspaceLink.click();
  await expect(page.getByTestId("cleanup-page")).toBeVisible();
  const edit = step("albums").getByRole("link", { name: /Modifica album e tag/ });
  await checkMobileThemes(page, async () => {
    await expect(edit).toBeVisible();
    await expect(workspaceLink).toHaveAttribute("href", /#\/cleanup$/);
  });
  await edit.click();
  await expect(page).toHaveURL(/#\/$/);
  await library.click();
  await page.keyboard.press("Control+k");
  await page.getByTestId("command-menu").getByRole("combobox").press("Enter");
  await expect(page.getByTestId("cleanup-page")).toBeVisible();

  // a tag edited after the export: step 2 asks for attention, and Export opens on the setup, not on the old report
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", "/api/tracks");
  await api.json("post", "/api/tracks/edit", { items: [{ track_id: tracks[0]!.id, ops: [{ op: "set", key: "COMMENT", values: ["edited after the export"] }] }] });
  await page.goto("/#/");
  await expect(step("export")).toHaveAttribute("data-state", "attention");
  await expect(workspaceLink).toHaveAttribute("href", /#\/$/);
  await expect(page.getByTestId("flow-attention-export")).toBeVisible();
  await step("export").getByRole("link").click();
  await expect(page.getByTestId("export-changed-note")).toBeVisible();
  await expect(page.getByTestId("run-view")).toHaveCount(0);
  await page.getByTestId("show-last-report").click();
  await expect(page.getByTestId("run-view")).toBeVisible();

  // the Export report offers "Continue to cleanup"; step 3 is the Cleanup page, with the Workspace item active
  await expect(page.getByTestId("cleanup-open")).toHaveAttribute("href", /#\/cleanup$/);
  await step("cleanup").getByRole("link").click();
  await expect(page).toHaveURL(/#\/cleanup$/);
  await expect(page.getByTestId("cleanup-page")).toBeVisible();
  await expect(step("cleanup").getByRole("link")).toHaveAttribute("aria-current", "step");
  await expect(workspaceLink).toHaveAttribute("aria-current", "page");
  // the old place of the cleanup redirects here
  await page.goto("/#/export?step=cleanup");
  await expect(page).toHaveURL(/#\/cleanup$/);
  await expect(page.getByTestId("cleanup-page")).toBeVisible();

  // the history moved to Tools: the old link lands there and lists the run
  await page.goto("/#/export?view=history");
  await expect(page).toHaveURL(/#\/tools\/history/);
  await expect(page.getByTestId("history-panel")).toBeVisible();
  // the history outlives the tests: runs of earlier tests are listed too
  await expect(page.getByTestId("history-run").first()).toBeVisible();
});

test("steps: with no workspace the Export page lands on the Workspace page", async ({ page }) => {
  await page.goto("/#/export");
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByTestId("catalog-view")).toBeVisible();
  await expect(page.getByTestId("flow-steps")).toHaveCount(0);
});
