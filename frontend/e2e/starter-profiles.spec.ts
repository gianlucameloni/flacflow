import { DESTINATIONS, type ExportProfile } from "../src/api/types";
import { expect, test } from "./fixtures";

test("starter profiles preview a destination and create separate profiles safely", async ({ page, api, state }) => {
  const before = await api.json<ExportProfile[]>("get", "/api/export-profiles");
  const existingName = before[0]!.name;
  try {
    await page.goto("/#/settings?tab=export&section=profiles");
    const opener = page.getByRole("button", { name: "Crea da un profilo di partenza" });
    const dialog = page.getByTestId("starter-profile-dialog");
    const name = dialog.getByRole("textbox", { name: "Nome del profilo" });
    const create = dialog.getByRole("button", { name: "Crea profilo di export" });
    const preview = dialog.getByTestId("starter-profile-preview");

    await opener.click();
    await expect(preview).toContainText(`${state.exportFlac}/Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.flac`);
    await name.fill(existingName);
    await expect(create).toBeDisabled();
    await expect(dialog.getByText("Scegli un altro nome. Questo è già in uso.")).toBeVisible();
    await dialog.getByRole("button", { name: "Annulla" }).click();
    expect(await api.json("get", "/api/export-profiles")).toEqual(before);

    const cases = [
      { id: "home", name: "Starter test FLAC", dest: "flac", ext: "flac", path: state.exportFlac },
      { id: "portable", name: "Starter test AAC", dest: "opus", ext: "m4a", path: state.exportPhone },
      { id: "car", name: "Starter test MP3", dest: "mp3", ext: "mp3", path: state.exportMp3 },
    ] as const;
    for (const item of cases) {
      await opener.click();
      await dialog.getByRole("combobox", { name: "Profilo di partenza" }).selectOption(item.id);
      await name.fill(item.name);
      if (item.id === "portable") {
        await expect(preview).toContainText("AAC · 256 kbps");
        await dialog.getByRole("textbox", { name: "Cartella base" }).fill(item.path);
      }
      if (item.id === "car") await expect(preview).toContainText("CBR 320 kbps, ID3v2.4");
      await expect(preview).toContainText(`${item.path}/Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.${item.ext}`);
      await create.click();
      await expect(dialog).toHaveCount(0);
      await expect(page.getByRole("button", { name: item.name, exact: true })).toBeVisible();
      const created = (await api.json<ExportProfile[]>("get", "/api/export-profiles")).find((profile) => profile.name === item.name)!;
      expect(DESTINATIONS.filter((d) => created[d].enabled)).toEqual([item.dest]);
      expect(created[item.dest].base_path).toBe(item.path);
      if (item.id === "portable") expect(created.opus).toMatchObject({ codec: "aac", bitrate: 256, cover_max_px: 600 });
      if (item.id === "car") expect(created.mp3).toMatchObject({ encoder_profile_id: expect.any(Number), cover_max_px: 500 });
    }
    expect((await api.json<ExportProfile[]>("get", "/api/export-profiles")).slice(0, before.length)).toEqual(before);
  } finally {
    const added = (await api.json<ExportProfile[]>("get", "/api/export-profiles")).filter((p) => p.name.startsWith("Starter test "));
    for (const profile of added) await api.json("delete", `/api/export-profiles/${profile.id}`);
  }
});
