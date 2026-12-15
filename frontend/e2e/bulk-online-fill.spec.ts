import { type Page, type Route } from "@playwright/test";
import { expect, test } from "./fixtures";

// DESIGN 18.20: bulk online fill. The job itself (MusicBrainz) is mocked at the API level with answers shaped like
// the backend's; the final apply goes to the real backend, so the tags written (and their undo) are checked for real.

interface Trk {
  id: number;
  tags: Record<string, string[]>;
}

const msg = (where: string) => ({ code: "intl.detail_bare", params: { where }, message: where });
const release = (tracks: number) => ({
  source: "musicbrainz", id: "musicbrainz:11", title: "Night Signals", artist: "Aria Nova", date: "2026-12-01", tracks, confidence: "full", detail: msg("musicbrainz"),
  country: null, formats: [], label: null, catno: null, barcode: null, discogs_id: null, provides: null, date_checked: true, date_matches: true,
});

function jobState(state: "idle" | "running" | "done", items: unknown[], total: number) {
  return {
    state, running: state === "running", done: state === "done" ? total : 1, total, current: "Aria Nova - Night Signals", tags: ["GENRE"], error: null,
    summary: { matched: items.filter((i) => (i as { status: string }).status === "matched").length, needs_look: items.filter((i) => (i as { status: string }).status === "needs_look").length, proposals: 0 },
    items,
  };
}

async function mockJob(page: Page, seen: { starts: unknown[]; cancels: number }, get: () => unknown) {
  await page.route("**/api/online-fill/job", async (route: Route) => {
    const req = route.request();
    if (req.method() === "POST") {
      seen.starts.push(req.postDataJSON());
      return route.fulfill({ status: 202, json: { started: true, total: 2 } });
    }
    return route.fulfill({ json: get() });
  });
  await page.route("**/api/online-fill/job/cancel", async (route) => {
    seen.cancels += 1;
    return route.fulfill({ json: { cancelling: true } });
  });
}

test("coverage dialog -> Fill from online -> jobs bar -> review -> Apply selected writes one changeset", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [a] = await api.albums();
  const { tracks } = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a!.id}/tracks`);
  const ids = tracks.map((t) => t.id);
  const field = (tag: string, value: string, source: string, level: string, ticked: boolean) => ({
    tag, value, source, release: `${source}:11`, level, ticked, track_ids: ids, scope: "album", current: [],
  });
  const matched = {
    album_id: a!.id, album: "Night Signals", artist: "Aria Nova", status: "matched", reason: null, release: release(ids.length), by_barcode: false, errors: [],
    fields: [field("GENRE", "Pop", "musicbrainz", "hint", false), field("LABEL", "Moon Records", "musicbrainz", "edition", true)],
  };
  const look = { album_id: a!.id + 1000, album: "Mystery", artist: "Nobody", status: "needs_look", reason: "no_match", release: null, by_barcode: false, fields: [], errors: [] };
  let state: "idle" | "running" | "done" = "idle";
  const seen = { starts: [] as unknown[], cancels: 0 };
  await mockJob(page, seen, () => (state === "done" ? jobState("done", [matched, look], 2) : jobState(state, [], 2)));

  await page.goto("/#/");
  await page.getByTestId("nav-tools").click();
  await page.getByTestId("tools-menu-tag-coverage").click();
  const dialog = page.getByTestId("coverage-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId("coverage-fill-all")).toBeEnabled();
  state = "running";
  await dialog.locator('[data-testid=coverage-fill][data-tag=GENRE]').click();
  await expect(dialog).toBeHidden();
  expect(seen.starts).toEqual([{ tags: ["GENRE"] }]);

  // the jobs bar shows it, with Stop and a link to the review
  const job = page.getByTestId("job-online-fill");
  await expect(job).toBeVisible();
  await expect(job).toContainText("Compilazione da online");
  await expect(job.getByRole("button", { name: "Interrompi" })).toBeVisible();
  await job.getByTestId("job-online-fill-review").click();
  const review = page.getByTestId("bulkfill-dialog");
  await expect(review).toBeVisible();
  await expect(page).toHaveURL(/bulkfill=1/);

  state = "done"; // the next poll brings the results
  await expect(review.getByTestId("bf-rows")).toBeVisible({ timeout: 10_000 });
  const rows = review.getByTestId("bf-row");
  await expect(rows).toHaveCount(2);
  const genre = rows.filter({ hasText: "GENRE" });
  const label = rows.filter({ hasText: "LABEL" });
  await expect(genre.getByTestId("bf-check")).not.toBeChecked(); // a genre is never pre-ticked
  await expect(label.getByTestId("bf-check")).toBeChecked();
  await expect(label.getByTestId("bf-value")).toHaveText("Moon Records");
  const needs = review.getByTestId("bf-look-row");
  await expect(needs).toHaveCount(1);
  await expect(needs).toContainText("Mystery");
  await expect(needs.getByTestId("bf-open-album")).toHaveAttribute("href", new RegExp(`#/album/${a!.id + 1000}\\?review=online_fill`));

  const apply = review.getByTestId("bf-apply");
  await expect(apply).toHaveText("Applica selezionati (1)");
  await review.getByTestId("bf-clear").click();
  await expect(apply).toBeDisabled();
  await review.getByTestId("bf-select-recommended").click();
  await genre.getByTestId("bf-check").check();
  await expect(apply).toHaveText("Applica selezionati (2)");
  await apply.click();
  await expect(review).toBeHidden();
  await expect(page.getByText(`${ids.length * 2} tag compilati da fonti online`)).toBeVisible();

  const after = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a!.id}/tracks`);
  for (const t of after.tracks) {
    expect(t.tags["GENRE"]).toEqual(["Pop"]);
    expect(t.tags["LABEL"]).toEqual(["Moon Records"]);
  }
  await api.json("post", "/api/workspace/undo"); // one undo takes both back
  const undone = await api.json<{ tracks: Trk[] }>("get", `/api/albums/${a!.id}/tracks`);
  for (const t of undone.tracks) expect(t.tags["LABEL"]).toBeUndefined();
});

test("Stop in the jobs bar cancels the bulk online fill", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const seen = { starts: [] as unknown[], cancels: 0 };
  await mockJob(page, seen, () => jobState("running", [], 3));
  await page.goto("/#/");
  const job = page.getByTestId("job-online-fill");
  await expect(job).toBeVisible();
  await job.getByRole("button", { name: "Interrompi" }).click();
  await expect.poll(() => seen.cancels).toBe(1);
});
