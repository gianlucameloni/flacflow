import type { PlayItem } from "../components/Player";

export type LyricsSource = { type: "workspace" | "library"; id: number };

export function lyricsSource(item: PlayItem): LyricsSource | null {
  if (item.sourceTrackId !== undefined && item.sourceTrackId > 0) {
    return { type: "workspace", id: item.sourceTrackId };
  }
  if (item.id < 0) return { type: "library", id: -item.id };
  return item.id > 0 && !item.audioUrl ? { type: "workspace", id: item.id } : null;
}

export type TimedLyric = { time: number; text: string };

const timestamp = /^\[(\d{1,6}):([0-5]?\d)(?:[.:](\d{1,3}))?\]/;
const wordTimestamp = /<\d{1,6}:[0-5]?\d(?:[.:]\d{1,3})?>/g;
const offsetTag = /^\s*\[offset:\s*([+-]?\d{1,12})\s*\]\s*$/im;

export function parseLrc(value: string): TimedLyric[] {
  // A positive offset moves the lyric earlier. Keep negative times so their original order is retained.
  const offset = Number(offsetTag.exec(value)?.[1] ?? 0) / 1000;
  const byTime = new Map<number, string>();
  for (const raw of value.split(/\r?\n|\r/)) {
    let line = raw.trim();
    const times: number[] = [];
    for (let match = timestamp.exec(line); match; match = timestamp.exec(line)) {
      const ms = Number((match[3] ?? "").padEnd(3, "0"));
      times.push(Number(match[1]) * 60 + Number(match[2]) + ms / 1000 - offset);
      line = line.slice(match[0].length).trimStart();
    }
    const text = line.replace(wordTimestamp, "").trim();
    for (const time of times) {
      const previous = byTime.get(time);
      byTime.set(time, previous && text && previous !== text ? `${previous}\n${text}` : previous || text);
    }
  }
  return [...byTime].sort(([a], [b]) => a - b).map(([time, text]) => ({ time, text }));
}
