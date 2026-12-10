import { expect, test } from "./fixtures";

// DESIGN 18.8: a disc total above the discs present is a decision with a one-click fix, with the default pipeline
test("disc total: DISCTOTAL=2 on a one-disc album shows the decision and Set DISCTOTAL removes it", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const tracks = (await api.json<{ tracks: { id: number }[] }>("get", `/api/albums/${album!.id}/tracks`)).tracks;
  await api.json("post", "/api/tracks/edit", {
    items: tracks.map((t) => ({ track_id: t.id, ops: [{ op: "set", key: "DISCTOTAL", values: ["2"] }] })),
  });

  await page.goto(`/#/album/${album!.id}`);
  const item = page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice 2 dischi" });
  await expect(item).toHaveCount(1);
  await expect(item).toHaveAttribute("data-tier", "decision");
  const fix = item.getByTestId("disc-total-fix");
  await expect(fix).toHaveText("Imposta DISCTOTAL a 1");

  await fix.click();
  await expect(page.getByTestId("status-item").filter({ hasText: "DISCTOTAL dice" })).toHaveCount(0);
  await expect(fix).toHaveCount(0);
});
