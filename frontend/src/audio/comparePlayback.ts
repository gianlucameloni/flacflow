import { passageLufs } from "./loudness";
import { apiHeaders } from "../api/client";
import { gainFromDb, renderEqualizer, type EqSettings } from "./equalizer";
import { audioWork, readBoundedAudio } from "./spectrumSource";

const PCM_LIMIT = 32 * 1024 * 1024;
const LEAD_IN = 2;
const SWITCH_SECONDS = 0.008;
export const MAX_PASSAGE_SECONDS = 10;
export const MIN_PASSAGE_SECONDS = 0.5;
export const ABX_TRIALS = 10;
export type Reference = 0 | 1;
type Pair<T> = [T, T];

type Window = { start: number; length: number; rate: number };
type EncodedAudio = (window: Window, signal: AbortSignal) => Promise<Response>;
type ComparisonSource = { eq: EqSettings; reference?: EqSettings } | { encoded: EncodedAudio };
export type MatchMode = "lufs" | "rms" | "off";
export type PassageLevel = { lufs: number | null; rmsDb: number | null; gainDb: number; adjustment: number };
export type ComparisonAudio = { levels: Pair<PassageLevel>; protection: number; matched: boolean; mode: MatchMode; codec?: string; loop: ReturnType<typeof createLoop> };

export function passageLimit(channels: number, rate: number, eq: boolean) {
  const maxFrames = PCM_LIMIT / (Math.max(1, Math.min(8, channels || 8)) * 4);
  return Math.min(MAX_PASSAGE_SECONDS, Math.floor(maxFrames / rate) - (eq ? LEAD_IN : 0));
}

export function drawTrials(count=ABX_TRIALS): Reference[] {
  return Array.from(crypto.getRandomValues(new Uint8Array(count)), (draw) => draw & 1 ? 1 : 0);
}

async function decodeWindow(response: Response, rate: number) {
  const data = await readBoundedAudio(response, PCM_LIMIT + 1024);
  return new OfflineAudioContext(1, 1, rate).decodeAudioData(data);
}

export function loadComparison(
  context: AudioContext, url: string, start: number, length: number, volume: number, source: ComparisonSource, signal: AbortSignal, requested: MatchMode = "rms",
) {
  return audioWork(signal, async (): Promise<ComparisonAudio> => {
    const rate = context.sampleRate;
    const from = "eq" in source ? Math.max(0, start - LEAD_IN) : start;
    const request = new URL(url, document.baseURI);
    request.searchParams.set("window_start", from.toFixed(6));
    request.searchParams.set("window_rate", String(rate));
    request.searchParams.set("window_length", (length + start - from).toFixed(6));
    const original = await decodeWindow(await fetch(request, { signal, headers: apiHeaders() }), rate);
    signal.throwIfAborted();
    let codec: string | undefined;
    let other: AudioBuffer;
    if ("eq" in source) {
      other = await renderEqualizer(original, { ...source.eq, enabled: true });
    } else {
      const response = await source.encoded({ start, length, rate }, signal);
      codec = response.headers.get("X-Audio-Codec") ?? undefined;
      other = await decodeWindow(response, rate);
    }
    signal.throwIfAborted();
    const first = Math.round((start - from) * rate);
    const frames = Math.min(Math.round(length * rate), original.length - first, other.length - first);
    if (frames < Math.floor((MIN_PASSAGE_SECONDS - 0.01) * rate)) throw new Error();
    const reference = "eq" in source && source.reference ? await renderEqualizer(original,source.reference) : original;
    signal.throwIfAborted();
    const buffers: Pair<AudioBuffer> = [reference, other];
    const stats = buffers.map((buffer) => measurePassage(buffer, first, frames)) as Pair<ReturnType<typeof measurePassage>>;
    const mode = requested === "lufs" && buffers.some(b => b.numberOfChannels > 2) ? "rms" : requested;
    const lufs = buffers.map(buffer => "eq" in source && buffer.numberOfChannels <= 2 ? passageLufs(buffer, first, frames) : null);
    const db = stats.map(({ rms }, i) => {
      if (mode === "lufs") return lufs[i]!;
      return mode === "rms" && rms >= 0.0001 ? 20 * Math.log10(rms) : null;
    });
    const matched = db.every(level => level !== null);
    const delta = matched ? db[0]! - db[1]! : 0;
    const levels = [gainFromDb(Math.min(0, -delta)), gainFromDb(Math.min(0, delta))] as const;
    const highest = Math.max(stats[0].peak * levels[0], stats[1].peak * levels[1]);
    const headroom = highest > 0 ? Math.min(1, gainFromDb(-1) / highest) : 1;
    return {
      matched, codec, mode, protection: 20 * Math.log10(headroom),
      // Include peak protection, but exclude the listener's master volume.
      levels: [
        { lufs: lufs[0]!, rmsDb: stats[0]!.rms > 0 ? 20 * Math.log10(stats[0]!.rms) : null, adjustment: 20 * Math.log10(levels[0]), gainDb: 20 * Math.log10(levels[0] * headroom) },
        { lufs: lufs[1]!, rmsDb: stats[1]!.rms > 0 ? 20 * Math.log10(stats[1]!.rms) : null, adjustment: 20 * Math.log10(levels[1]), gainDb: 20 * Math.log10(levels[1] * headroom) },
      ],
      loop: createLoop(context, buffers, first / rate, frames / rate, [levels[0] * headroom * volume, levels[1] * headroom * volume]),
    };
  });
}

/** Match the average RMS across channels of the exact passage heard in the loop. */
function measurePassage(buffer: AudioBuffer, first: number, frames: number) {
  let sum = 0;
  let peak = 0;
  const fade = Math.round(0.005 * buffer.sampleRate);
  for (let channel = 0; channel < buffer.numberOfChannels; channel++) {
    const samples = buffer.getChannelData(channel);
    for (let i = 0; i < fade; i++) {
      const taper = 0.5 - 0.5 * Math.cos(Math.PI * i / fade);
      samples[first + i]! *= taper;
      samples[first + frames - 1 - i]! *= taper;
    }
    for (let at = first; at < first + frames; at++) {
      const value = samples[at]!;
      sum += value * value;
      peak = Math.max(peak, Math.abs(value));
    }
  }
  return { rms: Math.sqrt(sum / (frames * buffer.numberOfChannels)), peak };
}

function createLoop(context: AudioContext, buffers: Pair<AudioBuffer>, start: number, duration: number, levels: Pair<number>) {
  let phase = 0;
  let startedAt = 0;
  let lanes: { source: AudioBufferSourceNode; gain: GainNode }[] = [];
  function position() {
    return lanes.length ? (phase + Math.max(0, context.currentTime - startedAt)) % duration : phase;
  }
  return {
    position,
    duration,
    start(side: Reference) {
      if (lanes.length) return;
      startedAt = context.currentTime + 0.015;
      lanes = buffers.map((buffer, index) => {
        const source = context.createBufferSource();
        const gain = context.createGain();
        source.buffer = buffer;
        source.loop = true;
        source.loopStart = start;
        source.loopEnd = start + duration;
        gain.gain.value = index === side ? levels[side] : 0;
        source.connect(gain).connect(context.destination);
        source.start(startedAt, start + phase);
        return { source, gain };
      });
    },
    select(side: Reference) {
      const time = context.currentTime;
      lanes.forEach(({ gain }, index) => {
        const parameter = gain.gain;
        if (typeof parameter.cancelAndHoldAtTime === "function") parameter.cancelAndHoldAtTime(time);
        else {
          const value = parameter.value;
          parameter.cancelScheduledValues(time);
          parameter.setValueAtTime(value, time);
        }
        parameter.linearRampToValueAtTime(index === side ? levels[side] : 0, time + SWITCH_SECONDS);
      });
    },
    pause() {
      if (!lanes.length) return;
      phase = position();
      for (const { source, gain } of lanes) {
        source.stop();
        source.disconnect();
        gain.disconnect();
      }
      lanes = [];
    },
  };
}
