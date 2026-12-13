/** Three spectrograms on the same clock, frequency grid and dBFS scale. */
export const LOW_DB = -96;
export const HIGH_DB = 0;
const MAX_COLUMNS = 640;
const ROWS = 144;

export type SpectrumPlanes = [Float32Array<ArrayBuffer>, Float32Array<ArrayBuffer>, Float32Array<ArrayBuffer>];

export interface SpectrumGrid {
  fftSize: number;
  sampleRate: number;
  width: number;
  height: number;
  minHz: number;
  maxHz: number;
}

export interface SpectrumTile {
  columns: number;
  original: Float32Array[];
  equalized: Float32Array[];
}

export function spectrumGrid(sampleRate: number, frames: number): SpectrumGrid {
  const fftSize = 2 ** Math.max(11, Math.min(13, Math.ceil(Math.log2(sampleRate / 12))));
  return {
    fftSize, sampleRate,
    width: Math.min(MAX_COLUMNS, Math.max(1, Math.ceil(frames / (fftSize / 4)))),
    height: ROWS,
    minHz: Math.max(20, sampleRate / fftSize),
    maxHz: sampleRate / 2,
  };
}

export function frequencyAt(grid: SpectrumGrid, fromBottom: number) {
  return grid.minHz * (grid.maxHz / grid.minHz) ** fromBottom;
}

/** Copy only the windows a tile needs. Center the FFT at each pixel's input sample. */
export function spectrumWindows(
  input: Float32Array, grid: SpectrumGrid, firstColumn: number, columns: number, firstFrame: number,
): Float32Array<ArrayBuffer> {
  const { fftSize, width } = grid;
  const frames = input.length - firstFrame;
  const out = new Float32Array(columns * fftSize);
  for (let j = 0; j < columns; j += 1) {
    const center = firstFrame + Math.floor(((firstColumn + j + 0.5) / width) * frames);
    const first = center - fftSize / 2;
    const from = Math.max(0, first);
    const to = Math.min(input.length, first + fftSize);
    out.set(input.subarray(from, to), j * fftSize + from - first);
  }
  return out;
}

/** Reuse the FFT tables and scratch space between tiles. */
export function spectrumAnalyzer(grid: SpectrumGrid): (tile: SpectrumTile) => SpectrumPlanes {
  const { fftSize: n, height, sampleRate } = grid;
  const bins = n / 2 + 1;
  const real = new Float64Array(n);
  const imag = new Float64Array(n);
  const order = new Uint32Array(n);
  const taper = new Float64Array(n);
  const cos = new Float64Array(n / 2);
  const sin = new Float64Array(n / 2);
  let taperSum = 0;
  for (let i = 0; i < n; i += 1) {
    order[i] = i === 0 ? 0 : (order[i >>> 1]! >>> 1) | ((i & 1) * (n >>> 1));
    taper[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / n);
    taperSum += taper[i]!;
    if (i < n / 2) {
      cos[i] = Math.cos(-2 * Math.PI * i / n);
      sin[i] = Math.sin(-2 * Math.PI * i / n);
    }
  }
  const frequencyBins = Array.from({ length: height }, (_, i) => {
    const low = frequencyAt(grid, i / height) * n / sampleRate;
    const high = frequencyAt(grid, (i + 1) / height) * n / sampleRate;
    const from = Math.min(bins - 1, Math.ceil(low));
    return [from, Math.max(from, Math.min(bins - 1, Math.floor(high)))];
  });
  const powers = [new Float64Array(bins), new Float64Array(bins), new Float64Array(bins)] as const;
  const gain = (2 / taperSum) ** 2;

  function accumulate(signal: Float32Array, column: number, power: Float64Array, dry?: Float32Array) {
    const base = column * n;
    let active = false;
    for (let i = 0; i < n; i += 1) {
      // Subtract paired time samples before windowing or taking a magnitude.
      const sample = signal[base + i]! - (dry?.[base + i] ?? 0);
      real[order[i]!] = sample * taper[i]!;
      active ||= sample !== 0;
    }
    if (!active) return;
    imag.fill(0);
    for (let size = 2; size <= n; size *= 2) {
      const half = size / 2;
      const step = n / size;
      for (let i = 0; i < n; i += size) {
        for (let j = 0; j < half; j += 1) {
          const a = i + j;
          const b = a + half;
          const c = cos[j * step]!;
          const s = sin[j * step]!;
          const r = real[b]! * c - imag[b]! * s;
          const im = real[b]! * s + imag[b]! * c;
          real[b] = real[a]! - r;
          imag[b] = imag[a]! - im;
          real[a] = real[a]! + r;
          imag[a] = imag[a]! + im;
        }
      }
    }
    for (let b = 0; b < bins; b += 1) {
      const edge = b === 0 || b === bins - 1;
      power[b] = power[b]! + (real[b]! ** 2 + imag[b]! ** 2) * (edge ? gain / 4 : gain);
    }
  }

  return ({ columns, original, equalized }) => {
    const length = columns * height;
    const planes: SpectrumPlanes = [new Float32Array(length), new Float32Array(length), new Float32Array(length)];
    for (let col = 0; col < columns; col += 1) {
      for (const power of powers) power.fill(0);
      for (const [ch, dry] of original.entries()) {
        const wet = equalized[ch]!;
        accumulate(dry, col, powers[0]);
        accumulate(wet, col, powers[1]);
        accumulate(wet, col, powers[2], dry);
      }
      for (const [i, levels] of planes.entries()) {
        const power = powers[i]!;
        for (const [row, [from, to]] of frequencyBins.entries()) {
          let peak = 0;
          for (let bin = from!; bin <= to!; bin += 1) peak = Math.max(peak, power[bin]!);
          const db = 10 * Math.log10(peak / original.length);
          levels[col * height + row] = Number.isFinite(db) ? Math.max(LOW_DB, Math.min(HIGH_DB, db)) : LOW_DB;
        }
      }
    }
    return planes;
  };
}
