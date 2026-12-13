import { expect, test } from "./fixtures";

test("a replacement preview can be confirmed as a reusable provider rule", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const provider = await api.json<{ id: number }>("post", "/api/providers", {
    name: "Replacement test", use_common: false,
  });
  const providerRules = async () => {
    const { providers } = await api.json<{ providers: { id: number; rules: unknown[] }[] }>("get", "/api/providers");
    return providers.find((item) => item.id === provider.id)?.rules;
  };

  try {
    await page.goto(`/#/album/${album!.id}`);
    await page.getByTestId("colmenu-tag:TITLE").click();
    await page.getByText("Trova e sostituisci…", { exact: true }).click();
    const dialog = page.getByTestId("bulk-dialog");
    await dialog.getByRole("textbox", { name: "Cerca", exact: true }).fill("Prism");
    await dialog.getByRole("textbox", { name: "Sostituisci con", exact: true }).fill("Prismatic");
    const save = dialog.getByTestId("save-provider-rule");
    await expect(save).toBeVisible();
    await expect(dialog.getByTestId("bulk-preview")).toContainText("Prismatic");
    await save.click();
    const confirm = dialog.getByTestId("confirm-provider-rule");
    await expect(confirm).toBeDisabled();
    await dialog.getByTestId("rule-target-provider").selectOption(String(provider.id));
    expect(await providerRules()).toEqual([]);
    await confirm.click();
    await expect(page.getByText("Regola salvata per Replacement test", { exact: true })).toBeVisible();
    expect(await providerRules()).toMatchObject([
      { type: "tag_replace", params: { tags: ["TITLE"], find: "Prism", replace: "Prismatic", ignore_case: true, drop_empty: true } },
    ]);
    await dialog.getByRole("button", { name: "Annulla", exact: true }).click();
    await expect(page.locator('[data-cell$=":tag:TITLE"]').first()).toContainText("Prism");
    await expect(page.locator('[data-cell$=":tag:TITLE"]').first()).not.toContainText("Prismatic");
  } finally {
    await api.json("delete", `/api/providers/${provider.id}`);
  }
});
