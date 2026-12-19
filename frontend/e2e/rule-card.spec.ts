import { checkMobileThemes } from "./mobileThemes";
import { expect, test } from "./fixtures";

test("rule card: the description grows to its full length when expanded, and Test works on the first album", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/settings?tab=albums&section=rules");
  const desc = page.getByTestId("rule-description").first();
  await expect(desc).toBeVisible();
  await expect(desc).toHaveClass(/line-clamp-2/); // collapsed: two lines at most
  await expect(desc).toHaveAttribute("title", /.{20,}/); // the full text stays in the tooltip
  await desc.click(); // the description sits inside the header button that opens the card
  await expect(desc).not.toHaveClass(/line-clamp/); // expanded: the whole text
  // the first album of the workspace is preselected, so Test is usable straight away
  await expect(page.getByTestId("rule-test").first()).toBeEnabled();
});

test("rule card: without a workspace Test is disabled and says why", async ({ page, api }) => {
  await api.closeWorkspace();
  await page.goto("/#/settings?tab=albums&section=rules");
  const test1 = page.getByTestId("rule-test").first();
  await expect(test1).toBeDisabled();
  await expect(test1).toHaveAttribute("title", /workspace/i);
});

test("rule switches and pattern targets share the save bar and preview", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  const saved = await api.json<{ common: { id: number; type: string; params: object; enabled: boolean }[] }>("get", "/api/providers");
  const strip = saved.common.find(r => r.type === "strip_patterns")!;
  const compilation = saved.common.find(r => r.type === "compilation")!;
  const writes: string[] = [];
  page.on("request", r => { if (r.method() === "PATCH") writes.push(r.url()); });
  try {
    await page.goto("/#/settings?tab=albums&section=rules");
    const bar = page.getByTestId("unsaved-bar");
    const toggle = page.getByRole("checkbox", { name: /the rule Compilation/ });
    await toggle.uncheck();
    await expect(bar).toBeVisible();
    await expect(toggle).toBeEnabled();
    await expect(toggle.locator("../..")).toHaveCSS("opacity", "1");
    await toggle.check();
    await expect(bar).toHaveCount(0);
    await toggle.uncheck();
    await page.getByTestId("unsaved-discard").click();
    await expect(toggle).toBeChecked();
    await page.getByRole("button", { name: "Expand the rule Strip patterns" }).click();
    const editor = page.getByTestId("strip-patterns");
    const albums = editor.getByRole("checkbox", { name: "Apply all patterns to ALBUM" });
    await albums.check();
    await albums.uncheck();
    await expect(bar).toHaveCount(0);
    await editor.getByRole("button", { name: "Add", exact: true }).click();
    const row = editor.locator("tbody tr").last();
    await row.getByRole("textbox").fill("(Explicit)");
    await row.getByRole("checkbox", { name: /ALBUM/ }).check();
    await expect(albums).toHaveJSProperty("indeterminate", true);
    await toggle.uncheck();
    const preview = page.waitForResponse("**/api/pipeline/test");
    await page.getByRole("button", { name: "Test all the rules" }).click();
    const response = await preview;
    expect(response.ok()).toBe(true);
    const rules = response.request().postDataJSON().rules;
    expect(rules.find(r => r.type === "strip_patterns").params.pattern_tags.at(-1)).toEqual(["TITLE", "ALBUM"]);
    expect((await response.json()).rule_types).not.toContain("compilation");
    expect(writes).toEqual([]);
    await page.getByTestId("unsaved-save").click();
    await expect(bar).toHaveCount(0);
    await page.reload();
    await expect(toggle).not.toBeChecked();
    await page.getByRole("button", { name: "Expand the rule Strip patterns" }).click();
    await expect(row.getByRole("checkbox", { name: /ALBUM/ })).toBeChecked();
    await expect(editor.locator("tbody tr").first().getByRole("checkbox", { name: /ALBUM/ })).not.toBeChecked();
    await checkMobileThemes(page, async () => {
      await expect(editor).toBeVisible();
      for (const tag of ["TITLE", "ALBUM"]) {
        const heading = editor.getByText(tag, { exact: true });
        expect(await heading.evaluate(el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight))).toBe(true);
      }
      await expect(row.getByRole("textbox")).toHaveValue("(Explicit)");
    });
  } finally {
    await api.json("patch", "/api/rules/" + strip.id, { params: strip.params });
    await api.json("patch", "/api/rules/" + compilation.id, { enabled: compilation.enabled });
  }
});

test("Use common rules previews the provider draft before saving", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  const { providers } = await api.json<{ providers: { id: number; name: string; use_common: boolean }[] }>("get", "/api/providers");
  const provider = providers.find(p => p.name === "OTOTOY")!;
  try {
    await page.goto("/#/settings?tab=albums&section=rules&provider=" + provider.id);
    const toggle = page.getByRole("checkbox", { name: /Use common rules/ });
    await toggle.uncheck();
    await page.getByTestId("unsaved-discard").click();
    await expect(toggle).toBeChecked();
    await toggle.uncheck();
    const preview = page.waitForResponse("**/api/pipeline/test");
    await page.getByRole("button", { name: "Test all the rules" }).click();
    expect((await (await preview).json()).rule_types).not.toContain("strip_patterns");
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(toggle).not.toBeChecked();
  } finally {
    await api.json("patch", "/api/providers/" + provider.id, { use_common: provider.use_common });
  }
});
