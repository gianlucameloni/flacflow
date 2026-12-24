import { expect, test } from "./fixtures";

test("identification keeps country preferences separate from hits and refreshes the submitted query", async ({ api, page }) => {
  const settings = "/api/settings/general";
  const { edition_markets } = await api.json<{ edition_markets: unknown }>("get", settings);
  try {
    await api.json("put", settings, { edition_markets: { global: ["US", "JP"], strict: true } });
    await api.openWorkspace("Acquisti/2026-12 OTOTOY");
    const [album] = await api.albums();
    const calls: URLSearchParams[] = [];
    page.on("request", r => {
      if (r.url().includes("/online-fill?")) calls.push(new URL(r.url()).searchParams);
    });
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/album/" + album!.id + "?review=normalize");
    await page.getByTestId("norm-next").click();
    const dialog = page.getByTestId("normalization");
    const summary = dialog.getByTestId("edition-market-summary");
    const preferences = dialog.getByRole("button", { name: "Edition preferences" });
    const retry = dialog.getByTestId("norm-search-retry");
    const changed = dialog.getByTestId("edition-markets-changed");
    const form = dialog.locator("details").filter({ hasText: "Advanced search" }).first();
    const add = async (code: string) => {
      await preferences.click();
      await dialog.getByTestId("markets-global").locator("select").selectOption(code);
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await expect(preferences).toBeVisible();
    };

    await expect(summary).toBeHidden();
    await expect(form).toBeHidden();
    await dialog.getByTestId("norm-search-options").press("Enter");
    await add("XW");
    expect(calls).toHaveLength(0);
    await dialog.getByTestId("norm-lookup").click();
    await expect(retry).toBeEnabled();
    await expect(summary).toContainText("MusicBrainz · US → JP → XW");
    await expect(summary.getByText("iTunes · US → JP", { exact: true })).toBeVisible();
    await expect(changed).toBeHidden();
    await add("IT");
    await expect(changed).toBeVisible();
    for (const count of [2, 3]) {
      await retry.click();
      await expect(retry).toBeEnabled();
      await expect(changed).toBeHidden();
      expect(calls).toHaveLength(count);
      expect(calls.at(-1)?.get("refresh")).toBe("true");
    }
    await form.locator("summary").click();
    await form.locator("input").first().fill("Rokudenashi");
    await form.locator("button[type=submit]").click();
    await expect(retry).toBeEnabled();
    await retry.click();
    await expect(retry).toBeEnabled();
    expect(calls).toHaveLength(5);
    expect(calls.at(-1)?.get("q")).toBe("artist:Rokudenashi");
    await dialog.getByTestId("norm-use-local").check();
    await expect(summary).toBeHidden();
    await expect(form).toBeHidden();
  } finally {
    await api.json("put", settings, { edition_markets });
    await api.closeWorkspace();
  }
});
