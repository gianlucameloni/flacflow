import { expect, listFiles, test } from "./fixtures";

test("restore a new export from the library activity preview", async ({ api, page, state }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [profile] = await api.json<{ id: number }[]>("get", "/api/export-profiles");
  const body = { profile_id: profile!.id, destinations: ["flac"], album_ids: null };
  const plan = await api.json<{ token: string }>("post", "/api/export/plan", body);
  const run = await api.json<{ id: number }>("post", "/api/export/runs", { ...body, token: plan.token, conflict: null });
  await expect.poll(async () => (await api.json<{ status: string }>("get", `/api/export/runs/${run.id}`)).status).toBe("done");
  expect(listFiles(state.exportFlac).length).toBeGreaterThan(0);
  await page.goto("/#/tools/history");
  await page.getByTestId("library-activity").getByRole("button", { name: "Anteprima ripristino" }).first().click();
  await page.getByRole("button", { name: "Conferma ripristino" }).click();
  await expect.poll(() => listFiles(state.exportFlac)).toEqual([]);
});
