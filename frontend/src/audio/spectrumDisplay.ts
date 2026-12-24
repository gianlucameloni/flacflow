import { frequencyAt, LOW_DB, type SpectrumGrid, type SpectrumPlanes } from "./spectrum";

export const views = ["absolute", "contrast", "compare"] as const;
export type View = (typeof views)[number];
export const range = 6;
export const tilt = 3;
const threshold = -80;

// Approximate Inferno and a blue/amber scale with a neutral midpoint.
export const intensity = [
  "#000004",
  "#1b0c41",
  "#4a0c6b",
  "#781c6d",
  "#a52c60",
  "#cf4446",
  "#ed6925",
  "#fb9b06",
  "#f7d13d",
  "#fcffa4",
];
export const changes = ["#56baff", "#2766a9", "#262832", "#b25f19", "#ffdc68"];
type Color = number[];
function palette(colors: string[]) {
  const stops = colors.map((hex) => [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)));
  return Array.from({ length: 257 }, (_, i) => {
    const x = (i / 256) * (stops.length - 1);
    const j = Math.min(Math.floor(x), stops.length - 2);
    return stops[j]!.map((n, k) => n + (stops[j + 1]![k]! - n) * (x - j));
  });
}
const heat = palette(intensity);
const signed = palette(changes);
const index = (fraction: number) => Math.round(256 * Math.max(0, Math.min(1, fraction)));

export function variation(dry: number, wet: number, preamp: number) {
  return dry < threshold || wet <= LOW_DB ? null : wet - dry - preamp;
}

export function displayScale(grid: SpectrumGrid, original: Float32Array, view: View, preamp: number) {
  const offsets = Array.from({ length: grid.height }, (_, row) =>
    view === "contrast" ? tilt * Math.log2(frequencyAt(grid, (row + 0.5) / grid.height) / 1000) : 0,
  );
  let high = 0;
  if (view === "contrast") {
    let peak = -48;
    for (const [i, level] of original.entries()) peak = Math.max(peak, level + offsets[i % grid.height]!);
    high = Math.ceil(peak);
  }
  return { view, preamp, offsets, high, low: view === "contrast" ? high - 48 : LOW_DB };
}
export type Scale = ReturnType<typeof displayScale>;

export function pixel(planes: SpectrumPlanes, pane: number, i: number, scale: Scale): Color {
  const { view, offsets, low, high, preamp } = scale;
  const level = planes[pane]![i]!;
  if (view === "compare" && pane !== 0) {
    const delta = variation(planes[0][i]!, planes[1][i]!, preamp);
    if (pane === 2) return delta === null ? heat[0]! : signed[index((delta / range + 1) / 2)]!;
    if (level <= LOW_DB) return heat[0]!;
    const base = heat[index((level - preamp - low) / (high - low))]!;
    if (delta === null) return base;
    const tint = signed[delta < 0 ? 0 : 256]!;
    const weight = (Math.min(1, Math.abs(delta) / range) * 0.65 * index((level - low) / 50)) / 256;
    return base.map((v, k) => v + (tint[k]! - v) * weight);
  }
  return heat[index((level + offsets[i % offsets.length]! - low) / (high - low))]!;
}

// Average power, not decibels, over the displayed columns.
export function meanPath(levels: Float32Array, height: number, first: number, count: number, preamp: number) {
  const power = new Float64Array(height);
  for (let i = first * height; i < (first + count) * height; i++) {
    const level = levels[i]!;
    if (level > LOW_DB) power[i % height]! += 10 ** (level / 10);
  }
  return Array.from(power, (p, row) => {
    const db = Math.max(LOW_DB, 10 * Math.log10(p / count) - preamp);
    return (row ? "L" : "M") + row + " " + (-db).toFixed(2);
  }).join("");
}
