import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test("identification keeps country preferences separate from hits and refreshes the current fields", async ({ api, page }) => {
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
    const toggle = dialog.getByTestId("norm-search-options");
    const lookup = dialog.getByTestId("norm-lookup");
    const height = (element: HTMLElement) => element.offsetHeight;
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(await toggle.evaluate(height)).toBe(await lookup.locator("..").evaluate(height));
    await toggle.press("Enter");
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(toggle.locator("svg")).toHaveCSS("transform", "matrix(-1, 0, 0, -1, 0, 0)");
    await add("XW");
    expect(calls).toHaveLength(0);
    await dialog.getByTestId("norm-lookup").click();
    await expect(retry).toBeEnabled();
    await expect(summary).toBeHidden();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(summary.locator("dt")).toHaveText(["MusicBrainz", "Discogs", "iTunes"]);
    const orders = summary.locator("dd");
    for (const index of [0, 1]) {
      await expect(orders.nth(index).locator("li")).toHaveText(["1. US", "2. JP", "3. XW"]);
    }
    await expect(orders.nth(2).locator("li")).toHaveText(["1. US", "2. JP"]);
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
    await toggle.click();
    await form.locator("summary").click();
    await form.locator("input").first().fill("Rokudenashi");
    await form.locator("button[type=submit]").click();
    await expect(form).toBeHidden();
    await expect(toggle).toBeFocused();
    await expect(retry).toBeEnabled();
    await retry.click();
    await expect(retry).toBeEnabled();
    expect(calls).toHaveLength(5);
    expect(calls.at(-1)?.get("q")).toBe("artist:Rokudenashi");
    await toggle.click();
    await form.locator("input").first().fill("");
    const title = form.locator("input").nth(1);
    await title.fill("Days in the Bluish House");
    await retry.click();
    await expect(retry).toBeEnabled();
    expect(calls.at(-1)?.get("q")).toBe("album:Days in the Bluish House");
    await toggle.click();
    await title.fill("");
    await retry.click();
    await expect(retry).toBeEnabled();
    expect(calls.at(-1)?.get("q")).toBe("");
    expect(calls.at(-1)?.get("refresh")).toBe("true");
    await toggle.click();
    const catalog = form.locator("input").last();
    await catalog.fill("https://music.apple.com/us/album/days-in-the-bluish-house/1273975257?i=123");
    await retry.click();
    await expect(retry).toBeEnabled();
    expect(calls.at(-1)?.get("q")).toBe("id:itunes:1273975257|store:US");
    await dialog.getByTestId("norm-use-local").check();
    await expect(summary).toBeHidden();
    await expect(form).toBeHidden();
  } finally {
    await api.json("put", settings, { edition_markets });
    await api.closeWorkspace();
  }
});

test.describe("Edition priority on mobile", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });

  test("six markets stay numbered after reordering and filtering by service", async ({ api, page }) => {
    const url = "/api/settings/general";
    const { edition_markets } = await api.json<{ edition_markets: unknown }>("get", url);
    try {
      await api.json("put", url, { edition_markets: { global: ["JP", "US", "XE", "IT", "XW", "GB"] } });
      await page.goto("/#/settings?tab=albums&section=online");
      const global = page.getByTestId("markets-global");
      await global.getByRole("button", { name: "Sposta prima US" }).tap();
      await page.getByText("Eccezioni per servizio").tap();
      await checkMobileThemes(page, async () => {
        await expect(global.locator("[draggable=true] span")).toHaveText(["1. US", "2. JP", "3. XE", "4. IT", "5. XW", "6. GB"]);
        await expect(page.getByTestId("markets-itunes").locator("li")).toHaveText(["1. US", "2. JP", "3. IT", "4. GB"]);
      });
    } finally {
      await api.json("put", url, { edition_markets });
    }
  });
});
