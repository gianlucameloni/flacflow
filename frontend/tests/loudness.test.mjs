import { test } from "node:test";
import assert from "node:assert/strict";
import { passageLufs } from "../src/audio/loudness.ts";

function measure(frequency, channels = 1, seconds = 2) {
  const sampleRate = 48000;
  const data = Float32Array.from({ length: seconds * sampleRate }, (_, i) =>
    i >= 2 * sampleRate ? 0 : 0.1 * Math.sin(2 * Math.PI * frequency * i / sampleRate));
  return passageLufs({ sampleRate, numberOfChannels: channels, getChannelData: () => data }, 0, data.length);
}

test("K weighting agrees with FFmpeg ebur128 for 0.1 amplitude mono tones", () => {
  for (const [frequency, expected] of [[60, -26.6], [1000, -23.0], [8000, -19.7]]) {
    assert.ok(Math.abs(measure(frequency) - expected) < 0.1);
  }
  assert.ok(Math.abs(measure(1000, 2) - measure(1000) - 3.01) < 0.01);
  assert.equal(measure(0), null);
  assert.ok(Math.abs(measure(1000, 1, 8) - measure(1000)) < 0.5);
});
