import { blockEnergies, integratedLufs } from "./loudness";

export interface WindowSamples {
  channels: Float32Array<ArrayBuffer>[];
  rate: number;
  first: number;
}

// Three intermediate phases per sample. Normalize the windowed sinc for unity DC.
const phases = [0.25, 0.5, 0.75].map((phase) => {
  const taps = Array.from({ length: 16 }, (_, i) => {
    const x = i - 7 - phase;
    return ((Math.sin(Math.PI * x) / (Math.PI * x)) * (1 + Math.cos((Math.PI * x) / 8))) / 2;
  });
  const sum = taps.reduce((a, b) => a + b, 0);
  return Float64Array.from(taps, (x) => x / sum);
});

const db = (peak: number) => (peak > 0 ? 20 * Math.log10(peak) : null);

export function dynamics({ channels, rate, first }: WindowSamples) {
  const frames = channels[0]!.length - first;
  const blocks = blockEnergies(
    { sampleRate: rate, numberOfChannels: channels.length, getChannelData: (i) => channels[i]! },
    first,
    frames,
  );
  const series = (count: number) =>
    Array.from(blocks, (_, end) => {
      if (end + 1 < count) return null;
      let power = 0;
      for (let i = end - count + 1; i <= end; i++) power += blocks[i]!;
      return power > 0 ? -0.691 + 10 * Math.log10(power / count) : null;
    });
  const momentary = series(4);
  const shortTerm = series(30);
  const histogram = Array<number>(16).fill(0);
  for (const value of momentary) {
    if (value === null || value < -70) continue;
    const index = Math.max(0, Math.min(15, Math.floor(value / 3) + 15));
    histogram[index] = histogram[index]! + 1;
  }
  let truePeak = 0;
  const peaks = channels.map((samples) => {
    let maximum = 0;
    const bins = Array<number>(Math.ceil((frames * 10) / rate)).fill(0);
    for (let i = first; i < samples.length; i++) {
      const abs = Math.abs(samples[i]!);
      maximum = Math.max(maximum, abs);
      const bin = Math.floor(((i - first) * 10) / rate);
      bins[bin] = Math.max(bins[bin]!, abs);
      if (i < 7 || i + 8 >= samples.length) continue;
      for (const kernel of phases) {
        let y = 0;
        for (let j = 0; j < 16; j++) y += kernel[j]! * samples[i - 7 + j]!;
        truePeak = Math.max(truePeak, Math.abs(y));
      }
    }
    truePeak = Math.max(maximum, truePeak);
    return bins.map(db);
  });
  return { momentary, shortTerm, peaks, integrated: integratedLufs(blocks), histogram, truePeak: db(truePeak) };
}
export type DynamicsData = ReturnType<typeof dynamics>;
