import { expect, test } from "./fixtures";

// Each test ends between the arrival of an intercepted response and its reading. The browser is closing at that point
// and Playwright has dropped the body. Without the page fixture the run fails with "Response has been disposed".
for (const delay of [5, 25]) {
  test(`a response read ${delay} ms after the end does not fail the test`, async ({ page }) => {
    let arrived = () => {};
    const response = new Promise<void>((resolve) => { arrived = resolve; });
    await page.goto("/#/");
    await page.route("**/api/health", async (route) => {
      const answer = await route.fetch();
      arrived();
      await new Promise((resolve) => setTimeout(resolve, delay));
      await route.fulfill({ response: answer, json: await answer.json() });
    });
    await page.evaluate(() => { void fetch("/api/health").catch(() => {}); });
    await response;
    expect(page.isClosed()).toBe(false);
  });
}
