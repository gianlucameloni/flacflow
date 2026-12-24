import type { SubsonicSettings } from "../src/api/types";
import { expect, test } from "./fixtures";

test("Subsonic settings enable playback access and manage per-device credentials", async ({ api, page, state }) => {
  const settings = () => api.json<SubsonicSettings>("get", "/api/subsonic");
  const initial = await settings();
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.route(`${state.baseURL}/music/**`, async (route) => {
    const url = new URL(route.request().url());
    url.pathname = url.pathname.slice("/music".length);
    await route.continue({ url: url.href });
  });

  try {
    await page.goto("/music/#/settings?tab=system&section=subsonic");
    const section = page.getByTestId("section-subsonic");
    await expect(section.getByRole("heading", { name: "Subsonic server" })).toBeVisible();
    await expect(section.getByRole("textbox", { name: "Server URL" })).toHaveValue(`${state.baseURL}/music/`);
    await expect(section.getByText(/enable scrobbling on the playback device/)).toBeVisible();
    const toggle = section.getByRole("checkbox", { name: "Enable Subsonic server" });
    await expect(toggle).not.toBeChecked();
    await toggle.click();
    await expect(toggle).toBeChecked();
    await expect.poll(async () => (await settings()).enabled).toBe(true);

    await section.getByRole("button", { name: "Add device" }).click();
    const add = page.getByRole("dialog", { name: "Add device" });
    await expect(add.getByRole("combobox", { name: "Preferred format" })).toHaveValue("");
    await add.getByRole("textbox", { name: "Device name" }).fill("Kitchen player");
    await add.getByRole("button", { name: "Create credentials" }).click();

    const credentials = page.getByRole("dialog", { name: "Device credentials" });
    await expect(credentials.getByText("FlacFlow only shows it once.", { exact: false })).toBeVisible();
    const username = await credentials.getByRole("textbox", { name: "Username" }).inputValue();
    const password = credentials.getByRole("textbox", { name: "Password" });
    expect(username).toBeTruthy();
    await expect(password).not.toHaveValue("");
    await credentials.getByRole("button", { name: "Close" }).click();
    await expect(password).toHaveCount(0);
    expect(await settings()).toEqual({
      enabled: true,
      devices: [...initial.devices, { username, profile_id: 1, name: "Kitchen player", format: "" }],
    });

    await page.reload();
    await expect(password).toHaveCount(0);
    const device = section.getByRole("listitem").filter({ hasText: username });
    await expect(device).toContainText("Automatic");
    await device.getByRole("button", { name: "Edit device" }).click();
    const edit = page.getByRole("dialog", { name: "Edit device" });
    await edit.getByRole("textbox", { name: "Device name" }).fill("Living room player");
    await edit.getByRole("combobox", { name: "Preferred format" }).selectOption("MP3");
    await edit.getByRole("button", { name: "Save" }).click();
    await expect(device).toContainText("Living room player");
    await expect(device).toContainText("MP3");
    expect((await settings()).devices).toContainEqual({ username, profile_id: 1, name: "Living room player", format: "MP3" });

    await toggle.click();
    await expect(toggle).not.toBeChecked();
    await expect.poll(async () => (await settings()).enabled).toBe(false);
    await device.getByRole("button", { name: "Revoke access" }).click();
    const revoke = page.getByRole("dialog", { name: "Revoke access for Living room player?" });
    await revoke.getByRole("button", { name: "Revoke access" }).click();
    await expect(device).toHaveCount(0);
    expect(await settings()).toEqual({ enabled: false, devices: initial.devices });
  } finally {
    for (const { username } of (await settings()).devices) {
      if (!initial.devices.some((device) => device.username === username)) {
        await api.json("delete", `/api/subsonic/devices/${encodeURIComponent(username)}`);
      }
    }
    await api.json("put", "/api/subsonic", { enabled: initial.enabled });
  }
});
