import { expect, test } from "@playwright/test";
import {
  EqFileError, eqPresetNameKey, formatEqJson, formatEqText, MAX_EQ_PRESETS,
  parseEqJson, parseEqText, responseCurve, WEB_AUDIO_SHELF_Q, type SavedPreset,
} from "../src/audio/eqFiles";
import { MAX_EQ_BANDS } from "../src/audio/equalizer";

const preset: SavedPreset = {
  name: "  Headphones  ",
  preampDb: -4.25,
  bands: [
    { type: "lowshelf", frequency: 105.123, gain: 5.3, q: 1.1 },
    { type: "peaking", frequency: 3000, gain: -3.2, q: 2 },
    { type: "highshelf", frequency: 10000, gain: -6, q: 0.4 },
  ],
};

function failure(action: () => unknown): EqFileError {
  try {
    action();
  } catch (error) {
    expect(error).toBeInstanceOf(EqFileError);
    return error as EqFileError;
  }
  throw new Error("Expected an EQ file error");
}

test("native JSON single presets and collections round-trip losslessly", () => {
  const json = formatEqJson([preset]);
  const trimmed = { ...preset, name: "Headphones" };
  expect(JSON.parse(json)).toEqual({ version: 1, format: "flacflow-eq", kind: "preset", preset: trimmed });
  expect(parseEqJson(`\uFEFF${json}`)).toEqual([trimmed]);
  const group = [trimmed, { ...trimmed, name: "Studio" }];
  expect(parseEqJson(formatEqJson(group, "collection"))).toEqual(group);
  expect(parseEqJson(formatEqJson([], "collection"))).toEqual([]);
  expect(eqPresetNameKey(" HEADPHONES ")).toBe(eqPresetNameKey("headphones"));
});

test("native JSON validation rejects ambiguous or unsupported presets with field details", () => {
  const valid = formatEqJson([preset]);
  expect(failure(() => parseEqJson(valid.replace('"version": 1', '"version": 2')))).toMatchObject({
    issue: "unsupported-version", parameter: "version", value: 2,
  });
  expect(failure(() => parseEqJson("{"))).toMatchObject({ issue: "invalid-json" });
  expect(failure(() => parseEqJson(valid.replace('"gain": 5.3', '"gain": "5.3"')))).toMatchObject({
    issue: "invalid-value", parameter: "preset.bands[1].gain",
  });
  expect(failure(() => formatEqJson([preset, { ...preset, name: " hEaDpHoNeS " }]))).toMatchObject({
    issue: "duplicate-name", parameter: "presets[2].name",
  });
  expect(failure(() => formatEqJson([{ ...preset, name: "    " }]))).toMatchObject({
    issue: "out-of-range", parameter: "preset.name", min: 1, max: 80,
  });
  const all = Array.from({ length: MAX_EQ_PRESETS }, (_, i) => ({ ...preset, name: `Headphones ${i + 1}` }));
  expect(parseEqJson(formatEqJson(all))).toHaveLength(MAX_EQ_PRESETS);
  expect(failure(() => formatEqJson([...all, preset]))).toMatchObject({ issue: "too-many-presets", max: MAX_EQ_PRESETS });
});

test("APO/AutoEq import handles the BOM, comments, disabled filters and spacing", () => {
  const source = [
    "\uFEFF# Equalizer APO",
    "  pReamP :  -5,5  dB   # amplifier",
    "; editorial note",
    "// another note",
    "Filter 2: OFF NO Fc 300 Hz",
    "Filter : ON None",
    "Filter 7:\tON PK   Gain -.25 dB \tFc 1.234 Hz  Q  1.50",
    "Filter: ON LSC Fc 105,25Hz Gain +4.50 dB Q  0.7",
    "Filter 80: ON HSC Fc  9000  Hz Gain -2.0 dB Q 1.2",
    "Preamp: +1.25 dB",
  ].join("\r\n");
  const { preset: read, shelfDeviations } = parseEqText(source, "  Portable  ", 48000);
  expect(read).toEqual({
    name: "Portable", preampDb: -4.25,
    bands: [
      { type: "peaking", frequency: 1234, gain: -0.25, q: 1.5 },
      { type: "lowshelf", frequency: 105.25, gain: 4.5, q: 0.7 },
      { type: "highshelf", frequency: 9000, gain: -2, q: 1.2 },
    ],
  });
  expect(shelfDeviations).toMatchObject([
    { line: 8, bandIndex: 1, type: "lowshelf", requestedQ: 0.7 },
    { line: 9, bandIndex: 2, type: "highshelf", requestedQ: 1.2 },
  ]);
  expect(parseEqText("Filter: OFF", "Flat", 48000).preset).toEqual({ name: "Flat", preampDb: 0, bands: [] });
});

test("APO imports its default shelf slope and explicit center-frequency slope", () => {
  const source = "Filter: ON LSC Fc 100 Hz Gain 10 dB\nFilter: ON HSC 12 dB Fc 1000 Hz Gain -8 dB";
  const result = parseEqText(source, "Shelves", 48000);
  const amplitude = 10 ** (10 / 40);
  const defaultQ = 1 / Math.sqrt((amplitude + 1 / amplitude) / 9 + 2);
  expect(result.preset.bands[0]!.q).toBeCloseTo(defaultQ, 12);
  expect(result.preset.bands[1]!.q).toBeCloseTo(WEB_AUDIO_SHELF_Q, 12);
  expect(result.shelfDeviations).toHaveLength(1);
});

test("APO rejects unsupported commands, filter types and over-limit values with line details", () => {
  const cases: { line: string; issue: string; parameter?: string }[] = [
    { line: "Include: other.txt", issue: "unsupported-command" },
    { line: "Channel: L R", issue: "unsupported-command" },
    { line: "GraphicEQ: 20 1; 100 0", issue: "unsupported-command" },
    { line: "Filter: ON LS Fc 100 Hz Gain 1 dB", issue: "unsupported-filter", parameter: "type" },
    { line: "Filter: ON PK Fc 100 Hz Gain 0 dB", issue: "missing-parameter", parameter: "q" },
    { line: "Filter: ON PK Fc 100 Hz Gain 1 dB Q 20", issue: "out-of-range", parameter: "q" },
    { line: "Filter: ON PK Fc 100 Hz Gain 19 dB Q 1", issue: "out-of-range", parameter: "gain" },
    { line: "Filter: ON PK Fc 16000 Hz Gain 1 dB Q 1", issue: "out-of-range", parameter: "frequency" },
    { line: "Filter: ON PK Fc 100 Hz Gain 1 dB Q 1 Q 2", issue: "duplicate-parameter", parameter: "q" },
    { line: "Filter: ON PK Fc 100 Hz Gain 1 dB Q 1 BW Oct 1", issue: "unsupported-command", parameter: "filter" },
    { line: "Preamp: -37 dB", issue: "out-of-range", parameter: "preampDb" },
    { line: "Preamp: Infinity dB", issue: "invalid-value", parameter: "preampDb" },
  ];
  for (const example of cases) {
    const error = failure(() => parseEqText(`# valid comment\n${example.line}`, "Sample", 32000));
    expect(error, example.line).toMatchObject({ issue: example.issue, line: 2, parameter: example.parameter });
  }
  expect(failure(() => parseEqText("Preamp: -22 dB\nPreamp: -15 dB", "Sample", 48000))).toMatchObject({
    line: 2, issue: "out-of-range", parameter: "preampDb", value: -37,
  });
  const tooMany = "Filter: ON PK Fc 100 Hz Gain 1 dB Q 1\n".repeat(MAX_EQ_BANDS + 1);
  expect(failure(() => parseEqText(tooMany, "Sample", 48000))).toMatchObject({
    issue: "too-many-bands", line: MAX_EQ_BANDS + 1, max: MAX_EQ_BANDS,
  });
  expect(failure(() => parseEqText("# no settings", "Sample", 48000))).toMatchObject({ issue: "empty" });
});

test("TXT export preserves actual response and never uses ambiguous decimal frequency notation", () => {
  const text = formatEqText(preset, 48000);
  expect(text).toContain("Fc 105.1230 Hz");
  expect(text).toContain(`LSC Fc 105.1230 Hz Gain 5.3 dB Q ${WEB_AUDIO_SHELF_Q}`);
  expect(text).toContain(`HSC Fc 10000 Hz Gain -6 dB Q ${WEB_AUDIO_SHELF_Q}`);
  const again = parseEqText(text, "Headphones", 48000);
  expect(again.shelfDeviations).toEqual([]);
  expect(again.preset.bands.map((band) => band.frequency)).toEqual(preset.bands.map((band) => band.frequency));
  const frequencies = [0, 20, 200, 2000, 8000, 10000, 16000, 24000];
  expect(responseCurve(again.preset, 48000, frequencies, true)).toEqual(responseCurve(preset, 48000, frequencies, false));
});

test("reported shelf peak describes the sample-rate-specific loss of response", () => {
  const text = "Filter: ON LSC Fc 1000 Hz Gain 12 dB Q 4";
  const rates = [32000, 96000];
  const peaks = rates.map((rate) => {
    const { preset, shelfDeviations } = parseEqText(text, "Shelf", rate);
    const peak = shelfDeviations[0]!;
    const testFrequencies = [0, peak.frequencyHz, 1000, rate / 2];
    const requested = responseCurve(preset, rate, testFrequencies, true);
    const actual = responseCurve(preset, rate, testFrequencies, false);
    expect(peak.maxDeltaDb).toBeGreaterThan(6);
    expect(peak.maxDeltaDb).toBeCloseTo(Math.abs(requested[1]! - actual[1]!), 8);
    expect(requested[0]).toBeCloseTo(12, 8);
    expect(requested[2]).toBeCloseTo(6, 8);
    expect(requested[3]).toBeCloseTo(0, 8);
    expect(actual[2]).toBeCloseTo(6, 8);
    return peak;
  });
  expect(peaks[0]!.frequencyHz).not.toBeCloseTo(peaks[1]!.frequencyHz, 1);
});

test("the actual curve matches the browser's fixed shelf and peaking responses", async ({ page }) => {
  const sampleRate = 48000;
  const frequencies = [20, 100, 440, 1000, 3000, 5000, 10000, 15000, 20000, 23999];
  const measured = await page.evaluate(({ preset, sampleRate, frequencies }) => {
    const context = new OfflineAudioContext(1, 1, sampleRate);
    const points = Float32Array.from(frequencies);
    const magnitude = new Float32Array(frequencies.length);
    const phase = new Float32Array(frequencies.length);
    const response = frequencies.map(() => preset.preampDb);
    for (const band of preset.bands) {
      const filter = context.createBiquadFilter();
      filter.type = band.type;
      filter.frequency.value = band.frequency;
      filter.gain.value = band.gain;
      filter.Q.value = band.q;
      filter.getFrequencyResponse(points, magnitude, phase);
      for (let i = 0; i < response.length; i += 1) {
        response[i] = response[i]! + 20 * Math.log10(magnitude[i]!);
      }
    }
    return response;
  }, { preset, sampleRate, frequencies });
  const actual = responseCurve(preset, sampleRate, frequencies, false);
  for (const [i, level] of measured.entries()) expect(level).toBeCloseTo(actual[i]!, 4);
});
