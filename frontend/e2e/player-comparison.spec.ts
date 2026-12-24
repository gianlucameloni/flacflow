import { expect, listFiles, test } from "./fixtures";

test("EQ comparison keeps both loops aligned, matches levels and scores blind trials", async ({ api, page, browserName }) => {
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.lang", "en");
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      this.loop = true;
      return play.call(this);
    };
    const start = AudioBufferSourceNode.prototype.start;
    const stop = AudioBufferSourceNode.prototype.stop;
    const starts: { when: number; offset: number; gain: GainNode }[] = [];
    const gains: GainNode[] = [];
    const monitor = { starts, stops: 0 };
    Object.assign(window, { comparisonMonitor: monitor });
    window.AudioContext = class extends window.AudioContext {
      override createBufferSource() {
        const node = super.createBufferSource();
        node.start = function (when = 0, offset = 0) {
          starts.push({ when, offset, gain: gains.at(-1)! });
          start.call(this, when, offset);
        };
        node.stop = function () {
          monitor.stops++;
          stop.call(this);
        };
        return node;
      }
      override createGain() {
        const gain = super.createGain();
        gains.push(gain);
        return gain;
      }
    };
    const random = Crypto.prototype.getRandomValues;
    Crypto.prototype.getRandomValues = function (array) {
      if (array instanceof Uint8Array && array.length === 10) return array.map((_, i) => i % 2) as typeof array;
      return random.call(this, array) as typeof array;
    };
  });
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("track-play").first().click();
  const player = page.getByTestId("player-toggle");
  await expect(player).toHaveAccessibleName("Pause");
  await page.getByTestId("player-eq-open").click();
  const eq = page.getByTestId("player-eq");
  const heading = eq.locator("[data-dialog-header] h2");
  await expect(heading).toBeFocused();
  await expect(heading).toHaveCSS("outline-style", "none");
  const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
  await page.keyboard.press(tab);
  await expect(eq.getByRole("button", { name: "Close", exact: true })).toBeFocused();
  await page.keyboard.press(tab);
  await expect(eq.getByRole("tab", { name: "Equalizer" })).toBeFocused();
  await page.keyboard.press(tab);
  await expect(eq.getByRole("checkbox").first()).toBeFocused();
  await eq.getByRole("spinbutton", { name: "Preamp (dB)" }).fill("-6");
  await eq.getByRole("spinbutton", { name: "Preamp (dB)" }).press("Tab");
  await eq.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("player-title").click();
  const details = page.getByTestId("player-details");
  const compareButton = details.getByRole("button", { name: "Compare A/B", exact: true });
  await expect(compareButton).toBeEnabled();
  await compareButton.click();
  const compare = page.getByTestId("audio-comparison");
  await expect(compare).toBeFocused();
  await expect(eq.getByRole("tab", { name: "A/B & ABX" })).toHaveAttribute("aria-selected", "true");
  await expect(eq.getByTestId("analysis-seek")).toBeVisible();
  await expect(compare).toContainText("EQ is off");
  await expect(player).toHaveAccessibleName("Pause");
  const controls = await compare.locator("form input, form select, form button").evaluateAll(items =>
    items.map(item => [item.getBoundingClientRect().top, item.getBoundingClientRect().height]));
  expect(controls).toHaveLength(4);
  for (const control of controls) expect(control).toEqual(controls[0]);
  const launch = compare.getByRole("button", { name: "Start A/B loop" });
  await launch.click();
  await expect(eq.getByTestId("analysis-seek")).toHaveCount(0);
  const levels = compare.getByTestId("comparison-levels");
  await expect(levels).toContainText("-6.0 dB");
  await expect(levels).toContainText("LUFS");
  await compare.getByRole("button", { name: "Stop loop" }).click();
  await expect(player).toHaveAccessibleName("Pause");
  await expect(compare).toContainText("EQ is off");
  await compare.getByRole("spinbutton", { name: "Length (seconds)" }).fill("1.2");
  await compare.getByRole("spinbutton", { name: "Start (seconds)" }).fill("1.1");
  const source = page.waitForRequest((request) => request.url().includes("window_length=2.300000"));
  await launch.click();
  expect(new URL((await source).url()).searchParams.get("window_start")).toBe("0.000000");
  await expect(compare.getByRole("button", { name: "Pause loop" })).toBeVisible();
  await expect(compare).toContainText("Passage loudness matched in LUFS.");
  await expect(player).toHaveAttribute("aria-label", "Play");
  const snapshot = () => page.evaluate(() => {
    const { starts, stops } = (window as unknown as {
      comparisonMonitor: { starts: { when: number; offset: number; gain: GainNode }[]; stops: number };
    }).comparisonMonitor;
    return { starts: starts.map(({ when, offset, gain }) => ({ when, offset, level: gain.gain.value })), stops };
  });
  const first = await snapshot();
  // The initial passage was replaced when we entered the shorter one.
  expect(first.stops).toBe(2);
  first.starts = first.starts.slice(2);
  expect(first.starts).toHaveLength(2);
  expect(first.starts[0]!.when).toBe(first.starts[1]!.when);
  expect(first.starts[0]!.offset).toBeCloseTo(1.1);
  expect(first.starts[0]!.offset).toBe(first.starts[1]!.offset);
  expect(first.starts[0]!.level).toBeCloseTo(10 ** (-6 / 20));
  await compare.getByRole("button", { name: "B · Equalized · Custom settings" }).click();
  await expect(compare.getByText("Playing · B · Equalized · Custom settings")).toBeVisible();
  await expect.poll(async () => (await snapshot()).starts.slice(-2).map(({ level }) => Math.round(level * 100))).toEqual([0, 100]);
  await compare.getByRole("button", { name: "Start ABX (10 trials)" }).click();
  for (const name of ["Equalizer", "Spectrogram", "Signal path"]) {
    await expect(eq.getByRole("tab", { name, exact: true })).toBeDisabled();
  }
  await expect(compare.getByRole("button", { name: "Edit EQ" })).toHaveCount(0);
  const mode = compare.getByLabel("Level matching");
  await expect(mode).toHaveValue("lufs");
  await expect(mode).toBeDisabled();
  await expect(compare.getByRole("spinbutton", { name: "Start (seconds)" })).toBeDisabled();
  for (let trial = 0; trial < 10; trial++) {
    await expect(compare.getByRole("status")).toHaveText(`Trial ${trial + 1} of 10`);
    await expect(compare.getByRole("button", { name: "X is A" })).toBeDisabled();
    await compare.getByRole("button", { name: "X", exact: true }).click();
    await expect(compare.getByRole("button", { name: "A · Original" })).toHaveAttribute("aria-pressed", "false");
    await expect(compare.getByRole("button", { name: "B · Equalized" })).toHaveAttribute("aria-pressed", "false");
    await expect(compare.locator("[aria-live=polite]")).toHaveText("Playing · X");
    await expect(compare.getByRole("status")).not.toContainText("Score");
    await expect(compare.getByTestId("comparison-levels")).toHaveCount(0);
    await compare.getByRole("button", { name: trial % 2 ? "X is B" : "X is A" }).click();
  }
  await expect(compare.getByRole("status")).toHaveText("Score 10 out of 10");
  await expect(compare).toContainText("0.0977%");
  expect((await snapshot()).starts).toHaveLength(4);
  for (const [value, message] of [["rms", "Passage levels matched by RMS."], ["off", "Original level difference."]] as const) {
    await mode.selectOption(value);
    await expect(compare).toContainText(message);
    expect((await snapshot()).starts.at(-2)!.level).toBeCloseTo(value === "off" ? 1 : 10 ** (-6 / 20));
  }
  await eq.getByRole("button", { name: "Close", exact: true }).click();
  await expect(compare).toHaveCount(0);
  await expect(page.getByTestId("player-details")).toBeVisible();
  await expect(player).toHaveAttribute("aria-label", "Pause");
  expect((await snapshot()).stops).toBe(8);
});

test("export compares a bounded encoder preview and cancels an in-flight passage", async ({ api, page, state }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/export");
  await expect(page.getByTestId("start-export")).toBeEnabled();
  await page.getByTestId("plan-rows").locator("summary").click();
  const action = page.getByTestId("compare-export-audio").and(page.getByRole("button", { name: /\.mp3$/i })).first();
  await action.click();
  const compare = page.getByTestId("audio-comparison");
  await compare.getByRole("spinbutton", { name: "Length (seconds)" }).fill("0.8");
  await compare.getByRole("spinbutton", { name: "Start (seconds)" }).fill("0.9");
  const received = page.waitForResponse((response) => response.url().endsWith("/api/export/plan/audio"));
  await compare.getByRole("button", { name: "Prepare passage" }).click();
  const encoded = await received;
  expect(encoded.status(), encoded.ok() ? undefined : await encoded.text()).toBe(200);
  expect(encoded.headers()["content-type"]).toBe("audio/wav");
  expect(encoded.headers()["x-audio-window-start"]).toBe("0.900000");
  await expect(compare.getByRole("button", { name: "B · MP3 export" })).toBeVisible();
  await compare.getByRole("button", { name: "B · MP3 export" }).click();
  await expect(compare.getByRole("button", { name: "B · MP3 export" })).toHaveAttribute("aria-pressed", "true");
  await compare.getByRole("button", { name: "Close", exact: true }).click();
  await action.click();
  let release = () => {};
  const blocked = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/export/plan/audio", async (route) => {
    await blocked;
    await route.abort().catch(() => undefined);
  });
  const requested = page.waitForRequest((request) => request.url().endsWith("/api/export/plan/audio"));
  const aborted = page.waitForEvent("requestfailed", (request) => request.url().endsWith("/api/export/plan/audio"));
  await compare.getByRole("button", { name: "Prepare passage" }).click();
  await requested;
  await compare.getByRole("button", { name: "Cancel preparation" }).click();
  await aborted;
  await page.unroute("**/api/export/plan/audio");
  await compare.getByRole("spinbutton", { name: "Length (seconds)" }).fill("1");
  await compare.getByRole("button", { name: "Prepare passage" }).click();
  await expect(compare.getByRole("button", { name: "Pause loop" })).toBeVisible();
  release();
  await expect(compare.getByRole("alert")).toHaveCount(0);
  await expect(compare.getByRole("button", { name: "Pause loop" })).toBeVisible();
  await compare.getByRole("button", { name: "Close", exact: true }).click();
  expect(listFiles(state.exportMp3)).toEqual([]);
  expect(listFiles(state.exportFlac)).toEqual([]);
});
