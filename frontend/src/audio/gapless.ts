import { apiHeaders } from "../api/client";
import { isLibraryPlayItem, type QueueEntry } from "./playQueue";
import { audioWork, readBoundedAudio } from "./spectrumSource";

const FILE_LIMIT = 48 * 1024 * 1024;
const PCM_LIMIT = 96 * 1024 * 1024;

export function eligible({ item }: QueueEntry, rate: number) {
  return isLibraryPlayItem(item) && item.format === "FLAC" && !!item.channels && item.channels <= 2
    && !!item.sampleRate && item.duration > 0 && !!item.size && item.size <= FILE_LIMIT
    && item.duration * Math.max(rate, item.sampleRate) * item.channels * 4 <= PCM_LIMIT;
}

async function decode(ctx: AudioContext, entry: QueueEntry, signal: AbortSignal) {
  const response = await fetch(entry.item.audioUrl!, { signal, headers: apiHeaders() });
  const bytes = await readBoundedAudio(response, FILE_LIMIT);
  // Recheck STREAMINFO before allocating PCM. Stored queues can outlive an index refresh.
  const header = new DataView(bytes);
  if (header.getUint32(0) !== 0x664c6143 || (header.getUint8(4) & 127) !== 0) throw new Error();
  const rate = header.getUint32(18) >>> 12;
  const channels = ((header.getUint8(20) >> 1) & 7) + 1;
  const frames = (header.getUint8(21) & 15) * 2 ** 32 + header.getUint32(22);
  if (!rate || !frames || channels !== entry.item.channels || rate !== entry.item.sampleRate
    || frames * Math.max(1, ctx.sampleRate / rate) * channels * 4 > PCM_LIMIT) throw new Error();
  const buffer = await audioWork(signal, () => ctx.decodeAudioData(bytes));
  if (Math.abs(buffer.duration - frames / rate) * ctx.sampleRate > 2) throw new Error();
  return buffer;
}

type Output = { context: AudioContext; connect: (node: AudioNode) => void };
type Clip = { entry: QueueEntry; buffer: AudioBuffer; gain: number };
type Voice = { source: AudioBufferSourceNode; level: GainNode; start: number; end: number };

function release(voice?: Voice) {
  if (!voice) return;
  voice.source.onended = null;
  voice.source.stop();
  voice.source.disconnect();
  voice.level.disconnect();
}

/** Only the current and upcoming sources live on the audio timeline. React follows the clock. */
export class Gapless extends EventTarget {
  readonly playbackRate = 1;
  readonly seeking = false;
  paused = true;
  ended = false;
  private offset: number;
  private clip?: Clip;
  private voice?: Voice;
  private next?: Clip;
  private scheduled?: Voice;
  private pending?: AbortController;
  private ahead?: AbortController;
  private timer?: number;
  private output?: Output;
  private gain = 1;

  constructor(public entry: QueueEntry, at: number, private outputReady: () => Promise<Output>) {
    super();
    this.offset = at;
  }

  get duration() { return this.clip?.buffer.duration ?? this.entry.item.duration; }
  get currentTime() {
    return this.voice ? Math.min(this.duration, Math.max(0, this.output!.context.currentTime - this.voice.start)) : this.offset;
  }
  set currentTime(at: number) {
    const running = !this.paused;
    this.stopNodes();
    this.offset = Math.max(0, Math.min(this.duration, at));
    this.ended = false;
    this.dispatchEvent(new Event("seeking"));
    if (running && this.clip) this.start();
    this.dispatchEvent(new Event("seeked"));
  }

  setGain(value: number) {
    this.gain = value;
    if (this.clip) this.clip.gain = value;
    if (this.voice) this.voice.level.gain.setTargetAtTime(value, this.output!.context.currentTime, 0.01);
  }

  async play() {
    if (!this.paused) return;
    this.paused = false;
    const pending = new AbortController();
    this.pending = pending;
    const timeout = window.setTimeout(() => {
      if (this.pending !== pending) return;
      pending.abort();
      this.pending = undefined;
      this.dispatchEvent(new Event("error"));
    }, 5000);
    try {
      const output = await this.outputReady();
      pending.signal.throwIfAborted();
      this.output = output;
      if (!this.clip) {
        const buffer = await decode(output.context, this.entry, pending.signal);
        pending.signal.throwIfAborted();
        this.clip = { entry: this.entry, buffer, gain: this.gain };
      }
      this.start();
    } catch {
      if (this.pending === pending) this.dispatchEvent(new Event("error"));
    } finally {
      clearTimeout(timeout);
      if (this.pending === pending) this.pending = undefined;
    }
  }

  private node(clip: Clip, when: number, offset = 0): Voice {
    const output = this.output!;
    const source = output.context.createBufferSource();
    source.buffer = clip.buffer;
    const level = output.context.createGain();
    level.gain.value = clip.gain;
    source.connect(level);
    output.connect(level);
    source.start(when, offset);
    const start = when - offset;
    return { source, level, start, end: start + clip.buffer.duration };
  }

  private start() {
    this.ended = false;
    this.voice = this.node(this.clip!, this.output!.context.currentTime + 0.025, this.offset);
    this.schedule();
    this.trackEnd();
  }

  private trackEnd() {
    this.timer = window.setInterval(() => this.dispatchEvent(new Event("timeupdate")), 125);
    this.dispatchEvent(new Event("playing"));
    const voice = this.voice!;
    voice.source.onended = () => {
      if (this.voice !== voice) return;
      clearInterval(this.timer);
      this.offset = this.duration;
      this.ended = true;
      this.paused = true;
      this.dispatchEvent(new Event("ended"));
    };
  }

  private schedule() {
    if (this.next && this.voice && this.output!.context.currentTime < this.voice.end) {
      this.scheduled = this.node(this.next, this.voice.end);
    }
  }

  async prepare(entry: QueueEntry, gain: Promise<number>) {
    this.cancelNext();
    const pending = new AbortController();
    this.ahead = pending;
    try {
      const [buffer, level] = await Promise.all([decode(this.output!.context, entry, pending.signal), gain]);
      pending.signal.throwIfAborted();
      this.next = { entry, buffer, gain: level };
      this.schedule();
    } catch {
      // The normal end handler can still open this track using the native player.
    }
  }

  advance(entry: QueueEntry) {
    if (!this.scheduled || !this.next || this.next.entry.key !== entry.key) return false;
    release(this.voice);
    this.voice = this.scheduled;
    this.clip = this.next;
    this.gain = this.next.gain;
    this.entry = entry;
    this.next = this.scheduled = undefined;
    this.paused = this.ended = false;
    this.trackEnd();
    return true;
  }

  cancelNext() {
    this.ahead?.abort();
    release(this.scheduled);
    this.next = this.scheduled = undefined;
  }

  private stopNodes() {
    clearInterval(this.timer);
    release(this.voice);
    release(this.scheduled);
    this.voice = this.scheduled = undefined;
  }

  pause() {
    this.offset = this.currentTime;
    this.pending?.abort();
    this.pending = undefined;
    this.stopNodes();
    this.paused = true;
    this.dispatchEvent(new Event("pause"));
  }

  dispose() {
    this.pause();
    this.cancelNext();
    this.clip = undefined;
  }
}
