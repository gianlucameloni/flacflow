import { EQ_LIMITS, FILTER_TYPES, MAX_EQ_BANDS, type EqBand } from "./equalizer";
import { shelfDifference, WEB_AUDIO_SHELF_Q } from "./eqResponse";

export { responseCurve, WEB_AUDIO_SHELF_Q } from "./eqResponse";

export type SavedPreset = { name: string; preampDb: number; bands: EqBand[] };
type EqJsonKind = "preset" | "collection";
export const MAX_EQ_PRESETS = 100;
export const MAX_EQ_PRESET_NAME = 80;
const FILE_FORMAT = "flacflow-eq";
const FILE_VERSION = 1;

export const eqPresetNameKey = (name: string): string => name.trim().normalize("NFC").toLowerCase();

export function suggestPresetName(base: string, presets: readonly SavedPreset[]): string {
  const keys = new Set(presets.map(p => eqPresetNameKey(p.name)));
  const chars = [...base.trim()];
  for (let i = 1; ; i++) {
    const suffix = i === 1 ? "" : ` (${i})`;
    const name = chars.slice(0, MAX_EQ_PRESET_NAME - suffix.length).join("").trimEnd() + suffix;
    if (!keys.has(eqPresetNameKey(name))) return name;
  }
}


export type EqFileIssue =
  | "invalid-json"
  | "invalid-format"
  | "unsupported-version"
  | "invalid-value"
  | "out-of-range"
  | "unsupported-command"
  | "unsupported-filter"
  | "missing-parameter"
  | "duplicate-parameter"
  | "duplicate-name"
  | "too-many-presets"
  | "too-many-bands"
  | "empty";

interface ErrorDetails {
  line?: number;
  parameter?: string;
  value?: string | number;
  min?: number;
  max?: number;
}

export class EqFileError extends Error {
  readonly line?: number;
  readonly parameter?: string;
  readonly value?: string | number;
  readonly min?: number;
  readonly max?: number;

  constructor(readonly issue: EqFileIssue, details: ErrorDetails = {}) {
    const where = [details.line === undefined ? "" : `Line ${details.line}`, details.parameter].filter(Boolean).join(", "); // i18n-ignore (structured errors are translated by their caller)
    const value = details.value === undefined ? "" : ` (${details.value})`;
    super(`${where ? `${where}. ` : ""}${issue}${value}`);
    this.name = "EqFileError";
    this.line = details.line;
    this.parameter = details.parameter;
    this.value = details.value;
    this.min = details.min;
    this.max = details.max;
  }
}

export interface ShelfDeviation {
  /** 1-based position in the text file and 0-based index in the imported preset. */
  line: number;
  bandIndex: number;
  type: "lowshelf" | "highshelf";
  requestedQ: number;
  actualQ: number;
  maxDeltaDb: number;
  frequencyHz: number;
}

const withoutBom = (text: string): string => text.replace(/^\uFEFF/, "");
const printable = (value: unknown) => typeof value === "string" ? value.slice(0, 120)
  : typeof value === "number" ? value : undefined;

function nameOf(value: unknown, parameter = "name"): string {
  if (typeof value !== "string") throw new EqFileError("invalid-value", { parameter, value: printable(value) });
  const name = value.trim();
  if (!name || [...name].length > MAX_EQ_PRESET_NAME) {
    throw new EqFileError("out-of-range", { parameter, min: 1, max: MAX_EQ_PRESET_NAME });
  }
  return name;
}

function numberIn(
  value: unknown, bounds: { min: number; max: number }, parameter: string, line?: number,
): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new EqFileError("invalid-value", { line, parameter, value: printable(value) });
  }
  if (value < bounds.min || value > bounds.max) {
    throw new EqFileError("out-of-range", { line, parameter, value, ...bounds });
  }
  return value;
}

function objectOf(value: unknown, parameter: string, keys?: readonly string[]): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new EqFileError("invalid-format", { parameter });
  }
  const unknown = keys && Object.keys(value).find((key) => !keys.includes(key));
  if (unknown !== undefined) throw new EqFileError("invalid-format", { parameter: `${parameter}.${unknown}` });
  return value as Record<string, unknown>;
}

function presetData(value: unknown, at: string): SavedPreset {
  const preset = objectOf(value, at, ["name", "preampDb", "bands"]);
  const name = nameOf(preset.name, `${at}.name`);
  const preampDb = numberIn(preset.preampDb, EQ_LIMITS.preampDb, `${at}.preampDb`);
  if (!Array.isArray(preset.bands)) throw new EqFileError("invalid-format", { parameter: `${at}.bands` });
  if (preset.bands.length > MAX_EQ_BANDS) {
    throw new EqFileError("too-many-bands", { parameter: `${at}.bands`, max: MAX_EQ_BANDS });
  }
  const bands = preset.bands.map((value, i): EqBand => {
    const field = `${at}.bands[${i + 1}]`;
    const band = objectOf(value, field, ["type", "frequency", "gain", "q"]);
    const type = FILTER_TYPES.find((type) => type === band.type);
    if (!type) throw new EqFileError("unsupported-filter", { parameter: `${field}.type`, value: printable(band.type) });
    return {
      type,
      frequency: numberIn(band.frequency, EQ_LIMITS.frequency, `${field}.frequency`),
      gain: numberIn(band.gain, EQ_LIMITS.gain, `${field}.gain`),
      q: numberIn(band.q, EQ_LIMITS.q, `${field}.q`),
    };
  });
  return { name, preampDb, bands };
}

function collectionData(value: unknown): SavedPreset[] {
  if (!Array.isArray(value)) throw new EqFileError("invalid-format", { parameter: "presets" });
  if (value.length > MAX_EQ_PRESETS) throw new EqFileError("too-many-presets", { max: MAX_EQ_PRESETS });
  const names = new Set<string>();
  return value.map((entry, i) => {
    const path = `presets[${i + 1}]`;
    const preset = presetData(entry, path);
    const key = eqPresetNameKey(preset.name);
    if (names.has(key)) throw new EqFileError("duplicate-name", { parameter: `${path}.name`, value: preset.name });
    names.add(key);
    return preset;
  });
}

export function parseEqJson(text: string): SavedPreset[] {
  let value: unknown;
  try {
    value = JSON.parse(withoutBom(text));
  } catch {
    throw new EqFileError("invalid-json");
  }
  const file = objectOf(value, "file");
  if (file.format !== FILE_FORMAT) throw new EqFileError("invalid-format", { parameter: "format" });
  if (file.version !== FILE_VERSION) {
    throw new EqFileError("unsupported-version", { parameter: "version", value: printable(file.version) });
  }
  objectOf(file, "file", ["format", "version", "kind", "preset", "presets"]);
  if (file.kind === "preset" && !Object.hasOwn(file, "presets")) return [presetData(file.preset, "preset")];
  if (file.kind === "collection" && !Object.hasOwn(file, "preset")) return collectionData(file.presets);
  throw new EqFileError("invalid-format", { parameter: "kind", value: printable(file.kind) });
}

export function formatEqJson(presets: readonly SavedPreset[], kind: EqJsonKind = presets.length === 1 ? "preset" : "collection"): string {
  const header = { format: FILE_FORMAT, version: FILE_VERSION, kind };
  if (kind === "preset") {
    if (presets.length !== 1) throw new EqFileError("invalid-format", { parameter: "preset" });
    return `${JSON.stringify({ ...header, preset: presetData(presets[0], "preset") }, null, 2)}\n`;
  }
  return `${JSON.stringify({ ...header, presets: collectionData(presets) }, null, 2)}\n`;
}

const FILTER_CODES = { PK: "peaking", LSC: "lowshelf", HSC: "highshelf" } as const;
const CODE_OF = { peaking: "PK", lowshelf: "LSC", highshelf: "HSC" } as const;
const NUMBER = /^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:e[+-]?\d+)?/i;
const APO_FREQUENCY = /^[+-]?(?:\d+(?:\u00a0\d+)*(?:[.,]\d*)?|[.,]\d+)(?:e[+-]?\d+)?/i;

function readNumber(rest: string, parameter: string, line: number, unit?: "hz" | "db"): [number, string] {
  const stripped = rest.trimStart();
  const token = (parameter === "frequency" ? APO_FREQUENCY : NUMBER).exec(stripped)?.[0];
  if (!token) throw new EqFileError("invalid-value", { line, parameter, value: printable(stripped) });
  let next = stripped.slice(token.length);
  let decimal = token.replace(/\u00a0/g, "").replace(",", ".");
  // APO treats a three-digit fractional group on Fc as a thousands separator (REW syntax).
  if (parameter === "frequency" && decimal.length >= 5 && /^[-+]?\d+\.\d{3}$/.test(decimal)) {
    decimal = decimal.replace(".", "");
  }
  if (unit) {
    const end = (unit === "hz" ? /^\s*h\s*z(?=\s|$)/i : /^\s*d\s*b(?=\s|$)/i).exec(next);
    if (!end) throw new EqFileError("invalid-value", { line, parameter, value: printable(stripped) });
    next = next.slice(end[0].length);
  } else if (next && !/^\s/.test(next)) {
    throw new EqFileError("invalid-value", { line, parameter, value: printable(stripped) });
  }
  return [Number(decimal), next.trimStart()];
}

function frequencyLimit(sampleRate: number): { min: number; max: number } {
  const { min, max } = EQ_LIMITS.frequency;
  const upper = Math.min(max, sampleRate * 0.499);
  if (!Number.isFinite(sampleRate) || upper < min) {
    throw new EqFileError("invalid-value", { parameter: "sampleRate", value: sampleRate });
  }
  return { min, max: upper };
}

function shelfSlopeToQ(gain: number, slope: number): number {
  const amplitude = 10 ** (gain / 40);
  return 1 / Math.sqrt((amplitude + 1 / amplitude) * (1 / slope - 1) + 2);
}

function parseBand(rest: string, line: number, frequencyRange: { min: number; max: number }): EqBand | null {
  if (/^OFF(?:\s|$)/i.test(rest) || /^ON\s+None$/i.test(rest)) return null;
  const heading = /^ON\s+(\S+)(?:\s+|$)/i.exec(rest);
  if (!heading) throw new EqFileError("invalid-value", { line, parameter: "state", value: printable(rest) });
  const code = heading[1]!.toUpperCase();
  const type = Object.hasOwn(FILTER_CODES, code) ? FILTER_CODES[code as keyof typeof FILTER_CODES] : undefined;
  if (!type) throw new EqFileError("unsupported-filter", { line, parameter: "type", value: code });
  rest = rest.slice(heading[0].length);

  let slope: number | undefined;
  if (type !== "peaking" && NUMBER.test(rest)) {
    const [value, next] = readNumber(rest, "slope", line, "db");
    // Equalizer APO expresses the optional RBJ shelf slope as S × 12.
    slope = numberIn(value, { min: Number.MIN_VALUE, max: 12 }, "slope", line) / 12;
    rest = next;
  }

  const fields: Partial<Record<"frequency" | "gain" | "q", number>> = {};
  while (rest) {
    const field = /^(Fc|Gain|Q)\s*/i.exec(rest);
    if (!field) throw new EqFileError("unsupported-command", { line, parameter: "filter", value: printable(rest) });
    const key = field[1]!.toLowerCase();
    const parameter = key === "fc" ? "frequency" : key === "gain" ? "gain" : "q";
    if (fields[parameter] !== undefined || (parameter === "q" && slope !== undefined)) {
      throw new EqFileError("duplicate-parameter", { line, parameter });
    }
    const [value, next] = readNumber(rest.slice(field[0].length), parameter, line, key === "fc" ? "hz" : key === "gain" ? "db" : undefined);
    fields[parameter] = numberIn(value, parameter === "frequency" ? frequencyRange : EQ_LIMITS[parameter], parameter, line);
    rest = next;
  }
  const required = (parameter: keyof typeof fields) => {
    const value = fields[parameter];
    if (value === undefined) throw new EqFileError("missing-parameter", { line, parameter });
    return value;
  };
  const frequency = required("frequency");
  const gain = required("gain");
  // For a center-frequency shelf with no explicit slope or Q, APO uses S = 0.9.
  const q = type === "peaking" ? required("q") : fields.q ?? numberIn(
    shelfSlopeToQ(gain, slope ?? 0.9), EQ_LIMITS.q, slope === undefined ? "q" : "slope", line,
  );
  return { type, frequency, gain, q };
}

export function parseEqText(text: string, name: string, sampleRate: number): { preset: SavedPreset; shelfDeviations: ShelfDeviation[] } {
  const frequencyRange = frequencyLimit(sampleRate);
  const bands: EqBand[] = [];
  const shelfDeviations: ShelfDeviation[] = [];
  let preampDb = 0;
  let preampLine: number | undefined;
  let found = false;
  for (const [i, raw] of withoutBom(text).split(/\r\n|\n|\r/).entries()) {
    const line = i + 1;
    const body = raw.split("#", 1)[0]!.trim();
    if (!body || body.startsWith(";") || body.startsWith("//")) continue;
    const command = /^(Preamp|Filter(?:\s+\d+)?)\s*:\s*(.*)$/i.exec(body);
    if (!command) throw new EqFileError("unsupported-command", { line, value: printable(body.split(":", 1)[0]) });
    found = true;
    const parameters = command[2]!;
    if (command[1]!.toLowerCase() === "preamp") {
      const [value, next] = readNumber(parameters, "preampDb", line, "db");
      if (next) throw new EqFileError("invalid-value", { line, parameter: "preampDb", value: printable(next) });
      preampDb += numberIn(value, EQ_LIMITS.preampDb, "preampDb", line);
      preampLine = line;
      continue;
    }
    const band = parseBand(parameters, line, frequencyRange);
    if (!band) continue;
    if (bands.length === MAX_EQ_BANDS) throw new EqFileError("too-many-bands", { line, max: MAX_EQ_BANDS });
    if (band.type !== "peaking" && band.gain !== 0 && Math.abs(band.q - WEB_AUDIO_SHELF_Q) > Number.EPSILON) {
      shelfDeviations.push({
        line, bandIndex: bands.length, type: band.type, requestedQ: band.q, actualQ: WEB_AUDIO_SHELF_Q,
        ...shelfDifference(band, sampleRate),
      });
    }
    bands.push(band);
  }
  if (!found) throw new EqFileError("empty");
  numberIn(preampDb, EQ_LIMITS.preampDb, "preampDb", preampLine);
  return { preset: { name: nameOf(name), preampDb, bands }, shelfDeviations };
}

export function formatEqText(preset: SavedPreset, sampleRate: number): string {
  const { preampDb, bands } = presetData(preset, "preset");
  const frequencyRange = frequencyLimit(sampleRate);
  const filters = bands.map((band, i) => {
    const frequency = numberIn(band.frequency, frequencyRange, `preset.bands[${i + 1}].frequency`);
    const number = String(frequency);
    // Trailing zero disambiguates three decimal places from APO's thousands syntax.
    const hz = /\.\d{3}$/.test(number) ? `${number}0` : number;
    const q = band.type === "peaking" ? band.q : WEB_AUDIO_SHELF_Q;
    return `Filter ${i + 1}: ON ${CODE_OF[band.type]} Fc ${hz} Hz Gain ${band.gain} dB Q ${q}`; // i18n-ignore (Equalizer APO file syntax)
  });
  return [`Preamp: ${preampDb} dB`, ...filters, ""].join("\n");
}
