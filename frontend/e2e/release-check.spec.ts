import { test, expect } from "./fixtures";
test.use({ locale: "en-US" });

const url = "https://api.github.com/repos/gianlucameloni/flacflow/releases/latest";
const info = "/#/settings?tab=system&section=info";

for (const [installed, message] of [
  ["0.9.9", "v0.10.0 is available."],
  ["v0.10.0", "You’re running the latest release."],
  ["0.0.0-dev", "Latest release on GitHub is v0.10.0."],
  ["1.0.0", "Latest release on GitHub is v0.10.0."],
] as const) {
  test("check GitHub on request from " + installed, async ({ page }) => {
    let calls = 0;
    await page.route("**/api/config", async route => {
      const response = await route.fetch();
      await route.fulfill({ json: { ...await response.json(), version: installed } });
    });
    await page.route(url, route => {
      calls++;
      return route.fulfill({ json: { tag_name: "v0.10.0", html_url: "https://example.org" } });
    });
    await page.goto(info);
    await expect(page.getByTestId("info-version")).toHaveText(installed);
    expect(calls).toBe(0);
    await page.getByRole("button", { name: "Check for updates on GitHub" }).click();
    await expect(page.getByTestId("info-settings")).toContainText(message);
    await expect(page.getByRole("link", { name: "Release notes" })).toHaveAttribute("href",
      "https://github.com/gianlucameloni/flacflow/releases/tag/v0.10.0");
    expect(calls).toBe(1);
  });
}

test("unavailable or malformed release data can be retried", async ({ page }) => {
  await page.goto(info);
  const check = page.getByRole("button", { name: "Check for updates on GitHub" });
  await check.click();
  await expect(page.getByText(/Couldn’t check/)).toBeVisible();
  await page.route(url, route => route.fulfill({ json: { tag_name: "v1.0.0-beta" } }), { times: 1 });
  await check.click();
  await expect(page.getByText(/Couldn’t check/)).toBeVisible();
  await page.route(url, route => route.fulfill({ json: { tag_name: "v1.0.0" } }));
  await check.click();
  await expect(page.getByRole("link", { name: "Release notes" })).toBeVisible();
});
