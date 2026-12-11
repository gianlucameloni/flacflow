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
