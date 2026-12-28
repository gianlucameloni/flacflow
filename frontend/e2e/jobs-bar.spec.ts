import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test("simultaneous jobs use counts until a total is known", async ({ page }) => {
  let progress = { phase: "sources", done: 11, total: 0 };
  await page.route("**/api/purchases/check", route => route.fulfill({ json: progress }));
  await page.route("**/api/library/scan", route => route.fulfill({
    json: { status: "running", files: 224 },
  }));
  await page.goto("/#/");
  const purchases = page.getByTestId("job-purchase-check");
  const library = page.getByTestId("job-library-scan");
  await expect(library).toContainText("224");
  await expect(purchases).toContainText("11 elementi");
  await expect(page.getByTestId("jobs-bar").getByRole("progressbar")).toHaveCount(0);
  expect((await purchases.boundingBox())!.y).toBe((await library.boundingBox())!.y);
  await checkMobileThemes(page, async () => {
    const first = (await purchases.boundingBox())!;
    expect((await library.boundingBox())!.y).toBeGreaterThanOrEqual(first.y + first.height);
    await expect(library.getByRole("button")).toBeVisible();
    expect(await library.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  });
  progress = { phase: "albums", done: 90, total: 532 };
  await expect(purchases.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "17");
  await expect(purchases).toContainText("90/532 album");
  await expect(library.getByRole("progressbar")).toHaveCount(0);
});
