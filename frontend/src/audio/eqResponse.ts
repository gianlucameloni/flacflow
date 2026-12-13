import type { EqBand } from "./equalizer";
import type { SavedPreset } from "./eqFiles";

/** Web Audio fixes shelf slope S at 1, equivalent to Q = 1/√2 in the RBJ formulas. */
export const WEB_AUDIO_SHELF_Q = Math.SQRT1_2;

type Coefficients = [number, number, number];
type Biquad = { numerator: Coefficients; denominator: Coefficients };

// https://webaudio.github.io/Audio-EQ-Cookbook/audio-eq-cookbook.html
function biquad(band: EqBand, sampleRate: number, requested: boolean): Biquad {
  const frequency = requested ? band.frequency : Math.min(band.frequency, sampleRate * 0.499);
  const q = requested || band.type === "peaking" ? band.q : WEB_AUDIO_SHELF_Q;
  const omega = 2 * Math.PI * frequency / sampleRate;
  const cos = Math.cos(omega);
  const alpha = Math.sin(omega) / (2 * q);
  const amplitude = 10 ** (band.gain / 40);
  if (band.type === "peaking") {
    return {
      numerator: [1 + alpha * amplitude, -2 * cos, 1 - alpha * amplitude],
      denominator: [1 + alpha / amplitude, -2 * cos, 1 - alpha / amplitude],
    };
  }
  const aPlus = amplitude + 1;
  const aMinus = amplitude - 1;
  const beta = 2 * Math.sqrt(amplitude) * alpha;
  if (band.type === "lowshelf") {
    return {
      numerator: [amplitude * (aPlus - aMinus * cos + beta), 2 * amplitude * (aMinus - aPlus * cos), amplitude * (aPlus - aMinus * cos - beta)],
      denominator: [aPlus + aMinus * cos + beta, -2 * (aMinus + aPlus * cos), aPlus + aMinus * cos - beta],
    };
  }
  return {
    numerator: [amplitude * (aPlus + aMinus * cos + beta), -2 * amplitude * (aMinus + aPlus * cos), amplitude * (aPlus + aMinus * cos - beta)],
    denominator: [aPlus - aMinus * cos + beta, 2 * (aMinus - aPlus * cos), aPlus - aMinus * cos - beta],
  };
}

function magnitude([first, middle, last]: Coefficients, cos: number, sin: number): number {
  // Factor the unit-magnitude e^(-jω) out to evaluate each polynomial using only one angle.
  return Math.hypot(middle + (first + last) * cos, (first - last) * sin);
}

function decibels(filter: Biquad, frequencyHz: number, sampleRate: number): number {
  const omega = 2 * Math.PI * frequencyHz / sampleRate;
  const cos = Math.cos(omega);
  const sin = Math.sin(omega);
  return 20 * Math.log10(magnitude(filter.numerator, cos, sin) / magnitude(filter.denominator, cos, sin));
}

/** Combined steady-state gain, including the preamp, at the caller's frequency samples. */
export function responseCurve(
  preset: SavedPreset, sampleRate: number, frequencies: readonly number[], requested: boolean,
): number[] {
  const filters = preset.bands.filter((band) => band.gain !== 0).map((band) => biquad(band, sampleRate, requested));
  return frequencies.map((frequency) => filters.reduce(
    (sum, filter) => sum + decibels(filter, frequency, sampleRate), preset.preampDb,
  ));
}

/** Estimate the peak of the absolute difference, refining the best sampled interval. */
export function shelfDifference(band: EqBand, sampleRate: number): { maxDeltaDb: number; frequencyHz: number } {
  const requested = biquad(band, sampleRate, true);
  const actual = biquad(band, sampleRate, false);
  // Sample octaves relative to the shelf center in the prewarped frequency domain.
  const center = Math.tan(Math.PI * band.frequency / sampleRate);
  const frequency = (octaves: number) => Math.atan(center * (2 ** octaves)) * sampleRate / Math.PI;
  function difference(octaves: number): number {
    const hz = frequency(octaves);
    return Math.abs(decibels(requested, hz, sampleRate) - decibels(actual, hz, sampleRate));
  }
  const step = 1 / 16;
  let best = 0;
  let maxDeltaDb = difference(best);
  for (let at = -8; at <= 8; at += step) {
    const delta = difference(at);
    if (delta > maxDeltaDb) {
      best = at;
      maxDeltaDb = delta;
    }
  }
  let left = best - step;
  let right = best + step;
  for (let i = 0; i < 32; i += 1) {
    const first = (2 * left + right) / 3;
    const second = (left + 2 * right) / 3;
    if (difference(first) < difference(second)) left = first;
    else right = second;
  }
  const peak = (left + right) / 2;
  const refined = difference(peak);
  return refined > maxDeltaDb
    ? { maxDeltaDb: refined, frequencyHz: frequency(peak) }
    : { maxDeltaDb, frequencyHz: frequency(best) };
}
