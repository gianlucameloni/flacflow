import { expect, test } from "./fixtures";

test("iTunes artwork and metadata are independent opt-ins on this server", async ({page, api}) => {
  const settings = "/api/settings/general";
  const off = {itunes_metadata:false, itunes_covers:false};
  try {
    await page.goto("/#/settings?tab=system&section=experimental");
    const art = page.getByTestId("itunes-covers");
    const names = page.getByTestId("itunes-metadata");
    await expect(art).not.toBeChecked();
    await expect(names).not.toBeChecked();
    await expect(page.getByTestId("section-experimental")).toContainText("licenza Apple");
    await art.check();
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(art).toBeChecked();
    await expect(names).not.toBeChecked();
    await art.uncheck();
    await names.check();
    await page.getByTestId("unsaved-save").click();
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await expect.poll(() => api.json("get", settings)).toMatchObject({itunes_metadata:true, itunes_covers:false});
  } finally {
    await api.json("put", settings, off);
  }
});
