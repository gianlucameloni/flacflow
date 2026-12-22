import { expect, test } from "./fixtures";

test("opening an album preserves export choices and returns to a fresh preview", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const album = (await api.json<{ id: number; name: string | null }[]>("get", "/api/albums")).find((a) => a.name?.includes("Spectrum"))!;
  const { tracks } = await api.json<{ tracks: { id: number; tags: Record<string, string[]> }[] }>(
    "get", `/api/albums/${album.id}/tracks`,
  );
  const track = tracks[0]!;
  await api.json("post", "/api/tracks/edit", { items: [{ track_id: track.id, ops: [{ op: "remove", key: "TRACKNUMBER" }] }] });
  const [standard] = await api.json<{ id: number }[]>("get", "/api/export-profiles");
  const alternate = await api.json<{ id: number }>("post", `/api/export-profiles/${standard!.id}/duplicate`);

  try {
    await page.setViewportSize({ width: 1100, height: 550 });
    await page.goto("/#/export");
    const setup = page.getByTestId("export-step-1");
    const profile = setup.locator("select");
    const mp3 = setup.getByRole("checkbox", { name: "MP3", exact: true });
    const albumRows = page.getByTestId("export-album-row");
    await profile.selectOption(String(alternate.id));
    await mp3.uncheck();
    await setup.getByRole("button", { name: "Nessuno", exact: true }).click();
    await albumRows.filter({ hasText: "Spectrum" }).getByRole("checkbox").check();

    const openAlbum = page.getByTestId("open-album");
    await openAlbum.scrollIntoViewIfNeeded();
    const scroll = await page.evaluate(() => window.scrollY);
    expect(scroll).toBeGreaterThan(0);
    await openAlbum.click();
    const returnLink = page.getByTestId("return-to-export");
    await expect(returnLink).toHaveText("Torna all’export");

    await page.goBack();
    await expect(openAlbum).toBeVisible();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(scroll);
    await expect(profile).toHaveValue(String(alternate.id));
    await expect(mp3).not.toBeChecked();
    await expect(albumRows.getByRole("checkbox", { checked: true })).toHaveCount(1);

    await openAlbum.click();
    await expect(returnLink).toBeVisible();
    await api.json("post", "/api/tracks/edit", {
      items: [{ track_id: track.id, ops: [{ op: "set", key: "TRACKNUMBER", values: track.tags.TRACKNUMBER }] }],
    });

    let release = () => {};
    const hold = new Promise<void>((resolve) => { release = resolve; });
    await page.route("**/api/export/plan", async (route) => {
      await hold;
      await route.continue();
    });
    try {
      await returnLink.click();
      await expect(page.getByTestId("plan-computing")).toBeVisible();
      await expect(page.getByTestId("start-export")).toBeDisabled();
      await expect(profile).toHaveValue(String(alternate.id));
      await expect(mp3).not.toBeChecked();
      await expect(albumRows.getByRole("checkbox", { checked: true })).toHaveCount(1);
    } finally {
      release();
    }
    await expect(page.getByTestId("start-export")).toBeEnabled();

    await page.getByTestId("flow-step-albums").getByRole("link").click();
    await expect(page).toHaveURL(/#\/$/);
    await page.goto(`/#/album/${album.id}`);
    await expect(page.getByTestId("go-export")).toBeVisible();
    await expect(returnLink).toHaveCount(0);
  } finally {
    await api.json("delete", `/api/export-profiles/${alternate.id}`);
  }
});

test("a sanitisation error opens just the affected track across destinations", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`);
  const id = tracks.at(-1)!.id;
  try {
    await api.json("put", "/api/settings/export", { dots_only: "" });
    await api.json("post", "/api/tracks/edit", {
      items: [{ track_id: id, ops: [{ op: "set", key: "TITLE", values: ["..."] }] }],
    });
    await page.goto("/#/export");
    const group = page.getByTestId("error-group").filter({ hasText: "TITLE → ..." });
    await expect(group.getByTestId("open-track")).toHaveCount(1);
    await group.getByTestId("open-track").click();
    await expect(page.getByTestId("return-to-export")).toBeVisible();
    const selected = page.locator('[role="row"][aria-selected="true"]');
    await expect(selected).toHaveCount(1);
    await expect(selected.locator(`[data-cell^="${id}:"]`).first()).toBeVisible();
  } finally {
    await api.json("put", "/api/settings/export", { dots_only: "．" });
  }
});

test("the error list groups multiple tracks once each", async ({ page, api }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  const album = (await api.json<{ id: number; name: string | null }[]>("get", "/api/albums")).find((a) => a.name?.includes("Spectrum"))!;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album.id}/tracks`);
  await api.json("post", "/api/tracks/edit", {
    items: tracks.slice(0, 2).map(({ id }) => ({ track_id: id, ops: [{ op: "remove", key: "TRACKNUMBER" }] })),
  });
  await page.goto("/#/export");
  const group = page.getByTestId("error-album").filter({ hasText: "Spectrum" }).getByTestId("error-group").filter({ hasText: "TRACKNUMBER" });
  const links = group.getByTestId("open-track");
  await expect(links).toHaveCount(2);
  await expect(links.first()).toBeHidden();
  await group.locator("summary").first().click();
  await expect(links.last()).toBeVisible();
});

test("folder artwork can be chosen from the export warning", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/Bandcamp/Glass Harbor - Tidal Maps");
  await page.goto("/#/export");
  const choose = page.getByTestId("plan-warnings").getByRole("link", { name: "Scegli la copertina" });
  await choose.click();
  const saved = page.waitForResponse((response) => response.url().endsWith("/api/tracks/pictures") && response.ok());
  await page.getByTestId("folder-image").first().click();
  await saved;
  await page.getByTestId("return-to-export").click();
  await expect(page.getByTestId("plan-workload")).toBeVisible();
  await expect(choose).toHaveCount(0);
});
