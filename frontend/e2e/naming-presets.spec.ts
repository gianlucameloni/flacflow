import type { ExportProfile } from "../src/api/types";
import { expect, test } from "./fixtures";

test("naming templates preview paths and change only the chosen destination on save", async ({ page, api }) => {
  const [profile] = await api.json<[ExportProfile]>("get", "/api/export-profiles");
  const custom = "{album}/Custom/{track:02} {title}";
  await api.json("put", `/api/export-profiles/${profile.id}`, { ...profile, flac: { ...profile.flac, template: custom } });

  await page.goto("/#/settings?tab=export&section=profiles");
  const template = page.getByTestId("dest-flac").locator("textarea");
  const presets = page.getByTestId("naming-presets-flac");
  await expect(template).toHaveValue(custom);
  await presets.locator("summary").click();
  await expect(presets.getByText("P/Pink Floyd/The Wall/Disc 2/01. Hey You.flac")).toBeVisible();
  await expect(template).toHaveValue(custom);
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  const alphabetical = presets.getByRole("button", { name: /Usa il modello: .*A alla Z/ });
  await alphabetical.click();
  const applied = "{albumartist|artist|initial}/{albumartist|artist}/{album}/{multidisc?Disc {disc}/}{track:02}. {title}";
  await expect(template).toHaveValue(applied);
  await expect(page.getByTestId("unsaved-bar")).toBeVisible();
  await page.getByTestId("unsaved-discard").click();
  await expect(template).toHaveValue(custom);
  await alphabetical.click();
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);

  const [saved] = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  expect(saved).toEqual({ ...profile, flac: { ...profile.flac, template: applied } });
});
