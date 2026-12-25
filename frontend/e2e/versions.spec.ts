import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, listFiles, test } from "./fixtures";

test("review two stores, defer, then choose one copy for rules and export", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "versions-"));
  try {
    for (const store of ["OTOTOY", "Qobuz/Yuki"]) {
      fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"),
        path.join(root, store, "Night Signals"), { recursive: true });
    }
    const originals = listFiles(root);
    await api.openWorkspace(path.basename(root));
    const albums = await api.json<{ id: number; folder_rel: string }[]>("get", "/api/albums");
    const qobuz = albums.find((album) => album.folder_rel.includes("Qobuz"))!;
    const ototoy = albums.find((album) => album.folder_rel.includes("OTOTOY"))!;
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/");
    const opener = page.getByTestId("compare-versions");
    for (const width of [375, 390]) {
      await page.setViewportSize({ width, height: 812 });
      await opener.press("Enter");
      const footer = page.getByTestId("version-comparison").locator("[data-dialog-footer]");
      await expect(footer.getByRole("button")).toHaveCount(4);
      for (const button of await footer.getByRole("button").all()) await expect(button).toBeInViewport({ ratio: 1 });
      if (width === 375) await footer.getByText("Decide later").click();
      else await page.keyboard.press("Escape");
      await expect(opener).toBeFocused();
    }
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByTestId("version-badge").first().click();
    const modal = page.getByTestId("version-comparison");
    await expect(modal).toContainText("Same audio MD5s");
    await expect(modal.getByRole("radio").first()).toBeInViewport({ ratio: 1 });
    await modal.locator("[data-dialog-header]").hover();
    await page.mouse.down();
    await page.mouse.move(2, 2);
    await page.mouse.up();
    await expect(modal).toBeVisible();
    await page.mouse.click(2, 2);
    await expect(modal).toBeHidden();
    await opener.click();
    await expect(page.getByTestId("versions-choose")).toBeEnabled();
    await expect(modal.getByRole("radio").first()).toBeChecked();
    await expect(modal.getByRole("radio", { checked: true })).toHaveCount(1);
    await expect(modal.getByRole("rowheader", { name: "ALBUM", exact: true })).toBeVisible();
    await expect(modal.getByRole("heading", { name: "Tracks" })).toBeVisible();
    await expect(modal.getByText("Same MD5", { exact: true })).toHaveCount(6);
    await modal.getByText("Decide later").click();
    await page.getByRole("tab", { name: /^Review/ }).click();
    await page.getByTestId("review-versions").getByRole("button", { name: "Compare versions" }).click();
    await modal.getByRole("radio", { name: /Qobuz/ }).check();
    await expect(page.getByTestId("versions-choose")).toBeEnabled();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("review-versions")).toHaveCount(0);
    expect(listFiles(root)).toEqual(originals);

    const toggle = page.getByTestId("toggle-set-aside");
    const checkToggle = async () => {
      await expect(page.getByTestId("action-bar").getByTestId("toggle-set-aside")).toBeVisible();
      await page.setViewportSize({ width: 390, height: 900 });
      await toggle.scrollIntoViewIfNeeded();
      await expect(toggle).toBeInViewport({ ratio: 1 });
      await page.setViewportSize({ width: 1280, height: 900 });
    };
    await page.getByRole("tab", { name: "By album" }).click();
    await expect(toggle).toHaveText("Show set aside (1)");
    await checkToggle();
    await expect(page.getByTestId("album-count")).toHaveText("1 album");
    await page.getByRole("tab", { name: "All tracks" }).click();
    const options = page.getByTestId("album-filter").locator("option");
    await expect(options).toHaveCount(2);
    await checkToggle();
    await expect(page.getByTestId("show-all")).toContainText("6");
    await toggle.click();
    await expect(options).toHaveCount(3);
    await expect(page.getByTestId("show-all")).toContainText("12");
    await page.getByTestId("album-filter").selectOption(String(ototoy.id));
    await page.getByRole("tab", { name: "By album" }).click();
    await expect(toggle).toHaveText("Hide set aside (1)");
    await expect(page.getByTestId("album-count")).toHaveText("2 albums");
    await toggle.click();
    await expect(page.getByTestId("album-count")).toHaveText("1 album");

    const plan = page.waitForRequest((r) => r.url().endsWith("/api/export/plan") && r.method() === "POST");
    await page.goto("/#/export");
    expect((await plan).postDataJSON().album_ids).toEqual([qobuz.id]);
    await page.goto(`/#/album/${ototoy.id}`);
    await page.getByTestId("album-version-excluded").getByRole("button", { name: "Review this copy again" }).click();
    await page.getByTestId("album-versions").getByRole("button", { name: "Compare versions" }).click();
    await expect(modal.getByRole("radio", { name: /OTOTOY/ })).toBeVisible();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("integrate another purchase and undo the tags and edition choice together", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "integration-"));
  const source = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals");
  try {
    for (const store of ["OTOTOY", "Qobuz"]) {
      fs.cpSync(source, path.join(root, store, "Night Signals"), { recursive: true });
    }
    await api.openWorkspace(path.basename(root));
    const albums = await api.json<{ id: number; folder_rel: string }[]>("get", "/api/albums");
    const qobuz = albums.find((album) => album.folder_rel.includes("Qobuz"))!;
    const ototoy = albums.find((album) => album.folder_rel.includes("OTOTOY"))!;
    const tracks = (id: number) => api.json<{ tracks: { id: number; tags: Record<string, string[]> }[] }>("get", `/api/albums/${id}/tracks`);
    const donor = (await tracks(qobuz.id)).tracks[0]!;
    await api.json("post", "/api/tracks/edit", { items: [{
      track_id: donor.id, ops: [{ op: "set", key: "MOOD", values: ["Moonlit"] }, { op: "set", key: "BARCODE", values: ["0123456789"] }],
    }] });
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/");
    await page.getByTestId("version-badge").first().click();
    const modal = page.getByTestId("version-comparison");
    await modal.getByRole("radio", { name: /OTOTOY/ }).check();
    await modal.getByRole("button", { name: "Integrate metadata" }).click();
    const integrate = page.getByTestId("version-integration");
    await expect(integrate.getByRole("combobox", { name: "Metadata copy" })).toContainText("Qobuz");
    await integrate.getByRole("button", { name: "Select missing fields" }).click();
    await integrate.getByText("1/2 fields selected", { exact: true }).click();
    await expect(integrate.getByRole("checkbox", { name: "Use proposed MOOD" })).toBeChecked();
    await expect(integrate.getByRole("checkbox", { name: "Use proposed BARCODE" })).not.toBeChecked();
    await expect(integrate.getByRole("row", { name: /MOOD.*Moonlit.*Moonlit.*Metadata copy/ })).toBeVisible();
    await integrate.getByTestId("apply-version-integration").click();
    await expect(page.getByTestId("version-badge")).toHaveCount(0);
    expect((await tracks(ototoy.id)).tracks[0]?.tags.MOOD).toEqual(["Moonlit"]);
    expect((await tracks(ototoy.id)).tracks[0]?.tags.BARCODE).toBeUndefined();
    await page.getByRole("button", { name: "Undo", exact: true }).last().click();
    await expect(page.getByTestId("version-badge").first()).toBeVisible();
    expect((await tracks(ototoy.id)).tracks[0]?.tags.MOOD).toBeUndefined();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("workspace and review continue through pending comparisons without reusing a choice", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "compare-next-"));
  try {
    for (const store of ["Qobuz", "Tidal"]) {
      for (const album of ["2026-12 OTOTOY/Night Signals", "HDtracks/Aria Nova - Spectrum", "Bandcamp/Glass Harbor - Tidal Maps"]) {
        fs.cpSync(path.join(state.source, "Acquisti", album), path.join(root, store, path.basename(album)), { recursive: true });
      }
    }
    const originals = listFiles(root);
    await api.openWorkspace(path.basename(root));
    await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
    await page.goto("/#/");
    await page.getByTestId("compare-versions").click();
    const modal = page.getByTestId("version-comparison");
    const groups = modal.getByRole("combobox");
    const choose = modal.getByTestId("versions-choose");
    const separate = modal.getByRole("button", { name: "Keep as separate albums" });
    await expect(groups.locator("option")).toHaveCount(3);
    const next = await groups.locator("option").nth(2).getAttribute("value");
    const columns = () => modal.locator("thead th").evaluateAll(cells => cells.map(cell => {
      const { x, width } = cell.getBoundingClientRect();
      return { x, width };
    }));
    const first = await columns();
    expect(first).toHaveLength(3);
    expect(first[1]!.width).toBeCloseTo(first[2]!.width, 0);
    await groups.selectOption({ index: 1 });
    expect(await columns()).toEqual(first);
    await modal.getByRole("radio", { name: /\/Tidal\// }).check();
    await expect(modal.getByRole("heading", { name: "Tracks" })).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(groups).toHaveValue(next!);
    expect(await columns()).toEqual(first);
    await expect(separate).toBeEnabled();
    await expect(choose).toBeEnabled();
    await expect(modal.getByRole("radio").first()).toBeChecked();
    await expect(modal.getByRole("radio", { checked: true })).toHaveCount(1);
    await modal.getByRole("button", { name: "Decide later" }).click();
    await expect(modal).toHaveCount(0);

    await page.getByRole("tab", { name: /^Review/ }).click();
    const review = page.getByTestId("review-versions");
    const buttons = review.getByRole("button", { name: "Compare versions" });
    await expect(buttons).toHaveCount(2);
    await buttons.last().click();
    await expect(groups).toHaveValue(next!);
    await separate.click();
    await expect(groups).toHaveCount(0);
    await expect(separate).toBeEnabled();
    await modal.getByRole("radio", { name: /Qobuz/ }).check();
    await page.keyboard.press("Enter");
    await expect(modal).toHaveCount(0);
    await expect(review).toHaveCount(0);
    expect(listFiles(root)).toEqual(originals);
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});


test.describe("manual comparison", () => {
  test.use({ hasTouch: true });

  test("compare different titles, cancel, then keep one of three", async ({ api, page, state }) => {
    const root = fs.mkdtempSync(path.join(state.source, "manual-versions-"));
    try {
      for (const album of ["2026-12 OTOTOY/Night Signals", "HDtracks/Aria Nova - Spectrum", "Bandcamp/Glass Harbor - Tidal Maps"]) {
        fs.cpSync(path.join(state.source, "Acquisti", album), path.join(root, path.basename(album)), { recursive: true });
      }
      const originals = listFiles(root);
      await api.openWorkspace(path.basename(root));
      await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
      await page.goto("/#/");
      const open = page.getByTestId("compare-selected");
      const modal = page.getByTestId("version-comparison");
      await expect(open).toHaveCount(0);
      await page.getByTestId("select-all-albums").check();
      await open.press("Enter");
      await expect(modal.getByRole("radio")).toHaveCount(3);
      await expect(modal.getByTestId("versions-choose")).toBeEnabled();
      const sizes = fs.readdirSync(root).map(name => {
        const dir = path.join(root, name);
        const size = fs.readdirSync(dir).filter(file => /\.(flac|mp3)$/i.test(file))
          .reduce((n, file) => n + fs.statSync(path.join(dir, file)).size, 0);
        return { name, size };
      });
      const largest = sizes.sort((a, b) => b.size - a.size)[0]!;
      await expect(modal.locator("label:has(input:checked)")).toContainText(largest.name);
      await expect(modal.getByText("Keep as separate albums")).toHaveCount(0);
      await modal.getByRole("button", { name: "Cancel" }).click();
      await expect(page.getByTestId("toggle-set-aside")).toHaveCount(0);
      await page.setViewportSize({ width: 390, height: 900 });
      await open.tap();
      await modal.getByRole("radio", { name: /Night Signals/ }).tap();
      await modal.getByTestId("versions-choose").tap();
      await expect(modal).toHaveCount(0);
      await expect(page.getByTestId("toggle-set-aside")).toHaveText("Show set aside (2)");
      await expect(page.getByTestId("album-count")).toHaveText("1 album");
      expect(listFiles(root)).toEqual(originals);
    } finally {
      await api.closeWorkspace();
      fs.rmSync(root, { recursive: true, force: true });
    }
  });
});

test("the larger audio copy starts selected even when it is on the right", async ({ api, page, state }) => {
  const root = fs.mkdtempSync(path.join(state.source, "largest-"));
  try {
    for (const store of ["First", "Second"]) {
      fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"),
        path.join(root, store, "Night Signals"), { recursive: true });
    }
    const audio = path.join(root, "Second/Night Signals/1_01_Opening.flac");
    const original = fs.statSync(audio).size;
    execFileSync("uv", ["run", "--project", "backend", "python", "-c",
      "import sys; from mutagen.flac import FLAC; f=FLAC(sys.argv[1]); f.save(padding=lambda info: info.padding+100)", audio],
      { cwd: path.resolve(import.meta.dirname, "../..") });
    expect(fs.statSync(audio).size).toBeGreaterThan(original);
    fs.writeFileSync(path.join(root, "First/Night Signals/notes.txt"), "A".repeat(4096));
    await api.openWorkspace(path.basename(root));
    await page.goto("/#/");
    await page.getByTestId("compare-versions").click();
    const modal = page.getByTestId("version-comparison");
    const radios = modal.getByRole("radio");
    await expect(radios.last()).toBeChecked();
    await expect(modal.locator("label:has(input:checked)")).toContainText("Second");
    await radios.first().check();
    await expect(radios.last()).not.toBeChecked();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("toggle-set-aside")).toHaveCount(0);
    await page.getByTestId("compare-versions").click();
    await expect(radios.last()).toBeChecked();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
