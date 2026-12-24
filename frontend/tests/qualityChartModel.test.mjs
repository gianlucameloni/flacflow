import assert from "node:assert/strict";
import test from "node:test";
import { chartData, chartScale, metrics } from "../src/components/qualityChartModel.ts";

function track(data, overrides = {}) {
  return { integrity: {}, sample_rate: 44100, analysis: { status: "done", data }, ...overrides };
}

test("missing and outdated results stay distinct from zero", () => {
  const data = { levels: { dr: 0, true_peak_db: 0, clipped_runs: 0 } };
  const { rows, first } = chartData([
    track(data), track(null), track(data, {integrity: {stale:true}}), track(data, {lossy:true}),
  ]);
  assert.equal(first, "dr");
  for (const key of metrics) {
    const scale = chartScale(rows, key);
    assert.equal(scale.measured, key === "cutoff" ? 0 : 1);
    assert.equal(scale.position(0), 0);
    assert.ok(scale.max > scale.min);
  }
  assert.deepEqual(rows.map(row => row.dr), [0, null, null, null]);
});

test("true peak includes both sides of zero", () => {
  const { rows, first } = chartData([-1, 0, 0.1].map(true_peak_db => track({levels:{true_peak_db}})));
  assert.equal(first, "truePeak");
  const scale = chartScale(rows, first);
  assert.equal(scale.position(-1), 0);
  assert.ok(scale.position(0) > 90 && scale.position(0) < 91);
  assert.equal(scale.position(0.1), 100);
  assert.equal(chartScale(rows.slice(0,1), first).max, 0);
});

test("mixed rates share a scale and missing cutoff stays missing", () => {
  const {rows, first} = chartData([track({cutoff_hz:20000}), track({sample_rate:96000,cutoff_hz:24000}), track({})]);
  assert.equal(first, "cutoff");
  assert.deepEqual(rows.map(row => row.nyquist), [22050,48000,22050]);
  assert.equal(rows[2].cutoff, null);
  assert.equal(chartScale(rows, first).position(24000), 50);
});
