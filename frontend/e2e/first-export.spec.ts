import { expect, test } from "./fixtures";

test("the empty workspace guide shows configured paths and can be dismissed", async ({ page, state }) => {
  await page.goto("/#/");
  const guide = page.getByTestId("first-export-guide");
  await expect(guide.getByRole("heading", { name: "Il tuo primo export" })).toBeVisible();
  await expect(guide.getByTestId("first-export-source")).toHaveText(state.source);
  await expect(guide.getByTestId("first-export-destinations")).toContainText(state.exportFlac);
  await expect(guide.getByTestId("first-export-destinations")).toContainText(state.exportMp3);

  const browse = page.getByTestId("browse-source");
  await browse.locator("summary").click();
  await expect(browse).not.toHaveAttribute("open", "");
  await guide.getByRole("button", { name: "Sfoglia la sorgente" }).click();
  await expect(browse).toHaveAttribute("open", "");
  await expect(browse.locator("summary")).toBeFocused();

  await guide.getByRole("link", { name: "Modifica i profili di export" }).click();
  await expect(page.getByTestId("section-profiles")).toBeVisible();
  await page.goto("/#/settings?tab=system&section=language");
  await page.getByTestId("language-select").selectOption("en");
  await page.goto("/#/");
  await expect(guide.getByRole("heading", { name: "Your first export" })).toBeVisible();
  await guide.getByRole("button", { name: "Hide setup guide" }).click();
  await page.reload();
  await expect(browse).toBeVisible();
  await expect(guide).toHaveCount(0);
  await page.getByRole("button", { name: "Show setup guide" }).click();
  await expect(guide).toBeVisible();
});

test("a loaded workspace skips the setup guide", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await expect(page.getByTestId("ws-source")).toBeVisible();
  await expect(page.getByTestId("first-export-guide")).toHaveCount(0);
});
