import { expect, test } from "./fixtures";

// 1x1 PNG served for the candidate thumbnails
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

const CANDIDATES = [
  { id: "itunes:1", provider: "itunes", title: "Night Signals", artist: "Yuki Tanaka", year: "2026", tracks: 6, thumb_url: "https://covers.invalid/itunes/thumb.png", full_url: "https://covers.invalid/itunes/full.jpg", width: 1400, height: 1400, exact: false, tracks_mismatch: false },
  { id: "caa:2", provider: "caa", title: "Night Signals (Deluxe)", artist: "Yuki Tanaka", year: "2026", tracks: 12, thumb_url: "https://covers.invalid/caa/thumb.png", full_url: "https://covers.invalid/caa/full.jpg", width: 1200, height: 1200, exact: true, tracks_mismatch: true },
];

test("cover search (mocked API): a small cover offers 'Find a better cover', the candidate is applied", async ({ page, api }) => {
  // 600 px covers count as small with a 1000 px minimum
  await api.json("put", "/api/settings/general", { cover_min_side: 1000 });
  {
    await api.openWorkspace("Acquisti/2026-12 OTOTOY");
    const [album] = await api.albums();

    let searchQuery: string | null = null;
    let applyBody: unknown = null;
    await page.route("**/covers.invalid/**", (route) => route.fulfill({ contentType: "image/png", body: PIXEL }));
    await page.route("**/api/albums/*/cover-search*", (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      searchQuery = new URL(route.request().url()).searchParams.get("q");
      return route.fulfill({ json: { candidates: CANDIDATES, errors: [], query: "Yuki Tanaka Night Signals", current: null, album_tracks: 6 } });
    });
    await page.route("**/api/albums/*/cover-search/apply", (route) => {
      applyBody = route.request().postDataJSON();
      return route.fulfill({ json: { changeset: null, workspace: {}, picture: { hash: "0".repeat(64), mime: "image/jpeg", width: 1400, height: 1400, size: 1000 } } });
    });

    await page.goto(`/#/album/${album!.id}`);
    // a note with a review action is a suggestion: its own row on the album page, not under Details
    const warning = page.getByTestId("status-suggestions").getByTestId("suggestion-item").filter({ hasText: /Copertina piccola/ });
    await expect(warning).toBeVisible();
    await warning.getByTestId("suggestion-review").click();

    // a drawer on the album page, not a modal: the track grid stays visible next to it
    const panel = page.getByTestId("review-panel");
    await expect(panel).toBeVisible();
    await expect(panel).toHaveAttribute("data-kind", "cover");
    await expect(page.getByTestId("track-grid")).toBeVisible();
    const dialog = page.getByTestId("cover-search-dialog");
    const cards = dialog.getByTestId("cover-candidate");
    await expect(cards).toHaveCount(2);
    expect(searchQuery).not.toBeNull();
    await expect(cards.nth(0)).toContainText("iTunes");
    await expect(cards.nth(0)).toContainText("fino a 1400×1400");
    await expect(cards.nth(1)).toContainText("Cover Art Archive");
    await expect(cards.nth(1)).toContainText("1200×1200");
    await expect(cards.nth(1)).toContainText("12 tracce (l'album ne ha 6)");

    const use = dialog.getByRole("button", { name: "Usa questa copertina" });
    await expect(use).toBeDisabled();
    await cards.nth(0).click();
    await expect(cards.nth(0)).toHaveAttribute("aria-pressed", "true");
    await use.click();

    expect(applyBody).toEqual({ full_url: "https://covers.invalid/itunes/full.jpg", provider: "itunes" });
    await expect(page.getByText("Copertina da iTunes applicata")).toBeVisible();
    await expect(panel).toBeHidden();
  }
});
