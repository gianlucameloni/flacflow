import { apiHeaders } from "../api/client";
import { renderEqualizer, type EqSettings } from "./equalizer";
import { spectrumGrid, spectrumWindows, type SpectrumGrid, type SpectrumPlanes } from "./spectrum";

const MAX_FILE_BYTES = 64 * 1024 * 1024;
const MAX_DECODED_BYTES = 96 * 1024 * 1024;
// Keep in step with the HTTP playback window. The hidden lead-in settles the EQ filters.
const MAX_WINDOW_BYTES = 32 * 1024 * 1024;
const WINDOW_SECONDS = 24;
const LEAD_IN_SECONDS = 2;
const TILE_COLUMNS = 16;

export interface SpectrumSource {
  audio: AudioBuffer;
  start: number;
  firstFrame: number;
  windowed: boolean;
}

interface SourceRequest {
  url: string;
  rate: number;
  duration: number;
  at: number;
  channels?: number;
  sourceRate?: number;
  size?: number;
  useWindow: boolean;
}

export interface PlayerSpectra {
  grid: SpectrumGrid;
  planes: SpectrumPlanes;
  start: number;
  end: number;
  windowed: boolean;
  frames: number;
  channels: number;
  leadIn: number;
}

class SizeLimit extends Error {}
export class SpectrumPreviewTooLarge extends Error {}

export function spectrumWindow(at: number, duration: number, rate: number, channels?: number) {
  const windowRate = Math.max(8000, Math.min(192000, rate));
  const span = Math.min(WINDOW_SECONDS, Math.floor(MAX_WINDOW_BYTES / (windowRate * Math.min(channels || 8, 8) * 4)));
  const visibleSpan = span - LEAD_IN_SECONDS;
  const start = Math.max(0, Math.min(at - visibleSpan / 2, duration > 0 ? duration - visibleSpan : Infinity));
  const decodeStart = Math.max(0, start - LEAD_IN_SECONDS);
  const end = Math.min(decodeStart + span, duration > 0 ? duration : Infinity);
  return { start, decodeStart, end, rate: windowRate };
}

// Web Audio decode and render cannot be interrupted. Finish the current one before allocating another.
let audioQueue = Promise.resolve();
export function audioWork<T>(signal: AbortSignal, task: () => Promise<T>): Promise<T> {
  const result = audioQueue.then(async () => {
    signal.throwIfAborted();
    const value = await task();
    signal.throwIfAborted();
    return value;
  });
  audioQueue = result.then(() => undefined, () => undefined);
  return result;
}

async function download(url: string, limit: number, signal: AbortSignal): Promise<ArrayBuffer> {
  const parsed = new URL(url, document.baseURI);
  const headers = /^https?:$/.test(parsed.protocol) && parsed.origin === location.origin ? apiHeaders() : undefined;
  const response = await fetch(parsed, { signal, headers });
  return readBoundedAudio(response, limit);
}

export async function readBoundedAudio(response: Response, limit: number): Promise<ArrayBuffer> {
  if (!response.ok || !response.body) throw new Error(String(response.status));
  const length = Number(response.headers.get("Content-Length"));
  if (length > limit) {
    await response.body.cancel();
    throw new SizeLimit();
  }
  const reader = response.body.getReader();
  const declared = length > 0 ? new Uint8Array(length) : null;
  const chunks: Uint8Array[] = [];
  let used = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (used + value.length > limit || (declared && used + value.length > declared.length)) throw new SizeLimit();
      if (declared) declared.set(value, used);
      else chunks.push(value);
      used += value.length;
    }
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  } finally {
    reader.releaseLock();
  }
  if (declared) return used === length ? declared.buffer : declared.buffer.slice(0, used);
  const joined = new Uint8Array(used);
  let at = 0;
  for (const chunk of chunks) {
    joined.set(chunk, at);
    at += chunk.length;
  }
  return joined.buffer;
}

function decode(url: string, limit: number, rate: number, signal: AbortSignal) {
  return audioWork(signal, async () => {
    const data = await download(url, limit, signal);
    signal.throwIfAborted();
    return new OfflineAudioContext(1, 1, rate).decodeAudioData(data);
  });
}

export async function loadSpectrumSource(request: SourceRequest, signal: AbortSignal): Promise<SpectrumSource> {
  const { url, rate, duration, channels, sourceRate, size, useWindow, at } = request;
  const windowUrl = new URL(url, document.baseURI);
  const canWindow = /^https?:$/.test(windowUrl.protocol) && windowUrl.origin === location.origin;
  const estimatedPcm = duration * Math.max(rate, sourceRate || rate) * (channels || 8) * 4;
  if (!useWindow && duration > 0 && estimatedPcm <= MAX_DECODED_BYTES && (!size || size <= MAX_FILE_BYTES)) {
    try {
      const audio = await decode(url, MAX_FILE_BYTES, rate, signal);
      if (audio.length * audio.numberOfChannels * 4 <= MAX_DECODED_BYTES) {
        return { audio, start: 0, firstFrame: 0, windowed: false };
      }
    } catch (error) {
      signal.throwIfAborted();
      if (!canWindow && !(error instanceof SizeLimit)) throw error;
      // Some playable containers only support decoding through the media element. Try the PCM window.
    }
  }

  if (!canWindow) throw new SpectrumPreviewTooLarge();
  const { start, decodeStart, rate: windowRate } = spectrumWindow(at, duration, rate, channels);
  windowUrl.searchParams.set("window_start", decodeStart.toFixed(6));
  windowUrl.searchParams.set("window_rate", String(windowRate));
  const audio = await decode(windowUrl.href, MAX_WINDOW_BYTES + 1024, rate, signal);
  const firstFrame = Math.min(audio.length - 1, Math.round((start - decodeStart) * rate));
  return { audio, firstFrame, start: decodeStart + firstFrame / rate, windowed: true };
}

export async function analyzePlayerSpectra(
  source: SpectrumSource, settings: EqSettings, signal: AbortSignal,
): Promise<PlayerSpectra> {
  const { audio: dry, start, firstFrame, windowed } = source;
  const wet = settings.enabled ? await audioWork(signal, () => renderEqualizer(dry, settings)) : dry;
  const frames = dry.length - firstFrame;
  const grid = spectrumGrid(dry.sampleRate, frames);
  const end = start + frames / dry.sampleRate;
  const planes = await analyzeTiles(dry, wet, grid, firstFrame, signal);
  const leadIn = settings.enabled ? firstFrame / dry.sampleRate : 0;
  return { grid, planes, start, end, windowed, frames, channels: dry.numberOfChannels, leadIn };
}

function analyzeTiles(
  dry: AudioBuffer, wet: AudioBuffer, grid: SpectrumGrid, firstFrame: number, signal: AbortSignal,
): Promise<SpectrumPlanes> {
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL("./spectrum.worker.ts", import.meta.url), { type: "module" });
    const length = grid.width * grid.height;
    const planes: SpectrumPlanes = [new Float32Array(length), new Float32Array(length), new Float32Array(length)];
    let firstColumn = 0;
    let columns = 0;

    function stop() {
      signal.removeEventListener("abort", abort);
      worker.terminate();
    }
    function fail(error: unknown) {
      stop();
      reject(error);
    }
    function abort() {
      fail(signal.reason);
    }
    function postTile() {
      columns = Math.min(TILE_COLUMNS, grid.width - firstColumn);
      try {
        const extract = (b: AudioBuffer) => Array.from(
          { length: b.numberOfChannels },
          (_, ch) => spectrumWindows(b.getChannelData(ch), grid, firstColumn, columns, firstFrame),
        );
        const original = extract(dry);
        const equalized = extract(wet);
        worker.postMessage({ columns, original, equalized }, [...original, ...equalized].map((p) => p.buffer));
      } catch (error) {
        fail(error);
      }
    }

    signal.addEventListener("abort", abort, { once: true });
    worker.onerror = fail;
    worker.onmessageerror = fail;
    worker.onmessage = ({ data }: MessageEvent<SpectrumPlanes>) => {
      for (const [i, tile] of data.entries()) planes[i]!.set(tile, firstColumn * grid.height);
      firstColumn += columns;
      if (firstColumn < grid.width) postTile();
      else {
        stop();
        resolve(planes);
      }
    };
    worker.postMessage({ grid });
    postTile();
  });
}
