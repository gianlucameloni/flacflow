import { expect, test } from "./fixtures";

for (const scenario of ["swap", "shared swap", "erase", "filter", "manual"] as const) {
  test("normalization artist " + scenario, async ({ api, page }) => {
    const shared = scenario === "shared swap";
    if (!shared) await page.setViewportSize({ width: 390, height: 844 });
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await api.openWorkspace("Acquisti/2026-12 OTOTOY");
    const [album] = await api.albums();
    const url = "/api/albums/" + album!.id;
    const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
    await api.json("post", "/api/tracks/edit", { items: tracks.map(track => ({
      track_id: track.id, ops: [
        { op: "remove", key: "ALBUMARTIST" },
        { op: "set", key: "ARTIST", values: [shared ? "Yuki Tanaka" : "Another Singer"] },
        { op: "set", key: "ALBUM", values: ["夜の合図"] },
      ],
    })) });
    const id = (key: string) => page.getByTestId("norm-" + key);
    const next = () => id("next").click();
    await page.goto("/#/album/" + album!.id + "?review=normalize");
    await id("include-rules").uncheck();
    await next();
    const row = page.getByTestId("album-credit").first();
    const primary = row.locator("input.norm-cell-input").first();
    if (scenario === "filter") {
      await next();
      await id("local-continue").click();
      await primary.fill("Local Artist");
      await primary.blur();
      await id("filter-changed").click();
      await expect(row).toBeVisible();
      await expect(page.getByText("No changes to show.", { exact: true })).toBeHidden();
      await expect(id("filter-manual")).toContainText("(1)");
      await id("filter-manual").click();
      await expect(primary).toHaveValue("Local Artist");
      return;
    }
    await id("lookup").click();
    await id("candidate").first().click();
    await next();
    await id("edition-continue").click();
    await expect(primary).toHaveValue("Yuki Tanaka");
    if (scenario === "swap" || shared) {
      await row.getByTestId("credit-variant").fill("田中ゆき");
      await row.locator(".norm-swap-btn").click();
      await expect(primary).toHaveValue("田中ゆき");
    } else if (scenario === "erase") {
      await primary.focus();
      await primary.press("End");
      for (const _ of "Yuki Tanaka") await primary.press("Backspace");
      await expect(primary).toHaveValue("");
      await primary.press("Tab");
      await expect(primary).toHaveValue("Yuki Tanaka");
    } else {
      await primary.fill("My Album Artist");
      await primary.blur();
      await primary.fill("");
      await primary.blur();
      await expect(primary).toHaveValue("My Album Artist");
    }
    const preview = page.waitForResponse(r => r.url().endsWith("/metadata-review/preview"));
    await next();
    await next();
    const response = await preview;
    const body = await response.json();
    expect(response.status(), JSON.stringify(body.detail)).toBe(200);
    expect(body.tracks).toHaveLength(6);
    for (const { after } of body.tracks) {
      expect(after.ARTIST).toEqual([shared ? "田中ゆき" : "Another Singer"]);
      if (scenario === "erase") expect(after.ALBUMARTIST).toEqual(["Yuki Tanaka"]);
      if (scenario === "manual") expect(after.ALBUMARTIST).toEqual(["My Album Artist"]);
      if (scenario === "swap" || shared) {
        expect(after.ALBUMARTIST).toEqual(["田中ゆき"]);
        expect(after.ALBUMARTIST_INTL).toEqual(["Yuki Tanaka"]);
      }
    }
    if (scenario === "erase" || shared) {
      await next();
      await id("confirm-ok").click();
      const undo = page.getByTestId("normalization").getByRole("button", { name: "Undo changes" });
      await expect(undo).toBeVisible();
      const albumArtists = async () => {
        const updated = await api.json<{ tracks: { tags: Record<string, string[]> }[] }>("get", url + "/tracks");
        return updated.tracks.map(track => track.tags.ALBUMARTIST?.[0]);
      };
      expect(await albumArtists()).toEqual(tracks.map(() => shared ? "田中ゆき" : "Yuki Tanaka"));
      await undo.click();
      await expect.poll(albumArtists).toEqual(tracks.map(() => undefined));
    }
  });
}
