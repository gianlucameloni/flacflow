export type EqBand = {
  type: "peaking" | "lowshelf" | "highshelf";
  frequency: number;
  gain: number;
  q: number;
};

export type EqSettings = {
  enabled: boolean;
  preampDb: number;
  bands: EqBand[];
};

export type ListenMode = "normal" | "original" | "equalized" | "difference";

export function effectiveListenMode(enabled: boolean, mode: ListenMode): Exclude<ListenMode, "normal"> {
  if (!enabled) return "original";
  return mode === "normal" ? "equalized" : mode;
}

export const MAX_EQ_BANDS = 12;
export const EQ_LIMITS = {
  frequency: { min: 20, max: 20_000 },
  gain: { min: -18, max: 18 },
  q: { min: 0.1, max: 18 },
  preampDb: { min: -36, max: 12 },
};
export const DEFAULT_BAND: EqBand = { type: "peaking", frequency: 1000, gain: 0, q: 1 };
export const DEFAULT_EQ: EqSettings = { enabled: false, preampDb: 0, bands: [] };
export const FILTER_TYPES = ["peaking", "lowshelf", "highshelf"] as const;

export function limitEq(value: number, limits: { min: number; max: number }, fallback: number): number {
  return Number.isFinite(value) ? Math.min(limits.max, Math.max(limits.min, value)) : fallback;
}

export const gainFromDb = (db: number) => 10 ** (db / 20);

function configureParam(param: AudioParam, value: number, context: BaseAudioContext, smooth: boolean) {
  if (smooth) {
    param.cancelScheduledValues(context.currentTime);
    param.setTargetAtTime(value, context.currentTime, 0.008);
  } else {
    param.value = value;
  }
}

/** Live and offline EQ share the same ordered Web Audio filters. Idle slots have unity gain. */
export function createEqualizerChain(context: BaseAudioContext, count = MAX_EQ_BANDS) {
  const preamp = context.createGain();
  const filters = Array.from({ length: count }, () => context.createBiquadFilter());
  let output: AudioNode = preamp;
  for (const filter of filters) {
    filter.type = "peaking";
    output.connect(filter);
    output = filter;
  }
  return {
    input: preamp,
    output,
    configure(settings: EqSettings, smooth = false) {
      const preampDb = limitEq(settings.preampDb, EQ_LIMITS.preampDb, 0);
      configureParam(preamp.gain, gainFromDb(preampDb), context, smooth);
      filters.forEach((filter, index) => {
        const band = settings.bands[index] ?? DEFAULT_BAND;
        filter.type = FILTER_TYPES.includes(band.type) ? band.type : "peaking";
        const frequency = limitEq(band.frequency, EQ_LIMITS.frequency, DEFAULT_BAND.frequency);
        const gain = limitEq(band.gain, EQ_LIMITS.gain, DEFAULT_BAND.gain);
        const q = limitEq(band.q, EQ_LIMITS.q, DEFAULT_BAND.q);
        configureParam(filter.frequency, Math.min(frequency, context.sampleRate * 0.499), context, smooth);
        configureParam(filter.gain, gain, context, smooth);
        configureParam(filter.Q, q, context, smooth);
      });
    },
  };
}

/** Render at the input buffer's sample rate, without playback volume or output-device gain. */
export async function renderEqualizer(input: AudioBuffer, settings: EqSettings): Promise<AudioBuffer> {
  if (!settings.enabled) return input;
  const context = new OfflineAudioContext(input.numberOfChannels, input.length, input.sampleRate);
  const source = context.createBufferSource();
  const chain = createEqualizerChain(context, Math.min(settings.bands.length, MAX_EQ_BANDS));
  source.buffer = input;
  source.connect(chain.input);
  chain.configure(settings);
  chain.output.connect(context.destination);
  source.start();
  return context.startRendering();
}

export function createLiveEqualizer(context: AudioContext) {
  const dry = context.createGain();
  const wet = context.createGain();
  const volume = context.createGain();
  const chain = createEqualizerChain(context);
  const input = context.createGain();
  input.connect(dry);
  input.connect(chain.input);
  wet.gain.value = 0;
  dry.connect(volume);
  wet.connect(volume);
  chain.output.connect(wet);
  volume.connect(context.destination);

  return {
    monitorEq(channels: number, size: number) {
      const count = Math.max(1, Math.min(8, channels || 2));
      const taps = [input,chain.output].map(node=>{
        const splitter = context.createChannelSplitter(count);
        const meters = Array.from({length:count}, (_, index)=>{
          const analyser=context.createAnalyser();
          analyser.fftSize=size;
          analyser.smoothingTimeConstant=0;
          splitter.connect(analyser,index);
          return analyser;
        });
        node.connect(splitter);
        return {node,splitter,meters};
      });
      const tmp = new Float32Array(size/2);
      return {
        read(side:number, bins:Float32Array<ArrayBuffer>) {
          bins.fill(-Infinity);
          for(const meter of taps[side]!.meters){
            meter.getFloatFrequencyData(tmp);
            for(let i=0;i<bins.length;i++) bins[i]=Math.max(bins[i]!,tmp[i]!);
          }
        },
        disconnect(){for(const {node,splitter} of taps){node.disconnect(splitter);splitter.disconnect()}}
      };
    },
    monitorOutput(channels: number) {
      const count = Math.max(1, Math.min(8, channels || 8));
      const splitter = context.createChannelSplitter(count);
      const meters = Array.from({ length: count }, (_, channel) => {
        const analyser = context.createAnalyser();
        analyser.fftSize = 16384;
        splitter.connect(analyser, channel);
        return analyser;
      });
      const waveform = new Float32Array(16384);
      const channelBins = new Uint8Array(8192);
      volume.connect(splitter);
      return {
        spectrum(bins: Uint8Array<ArrayBuffer>) {
          meters[0]!.getByteFrequencyData(bins);
          for (let channel = 1; channel < meters.length; channel++) {
            meters[channel]!.getByteFrequencyData(channelBins);
            for (let i = 0; i < bins.length; i++) bins[i] = Math.max(bins[i]!, channelBins[i]!);
          }
        },
        peak() {
          let peak = 0;
          for (const meter of meters) {
            meter.getFloatTimeDomainData(waveform);
            for (const sample of waveform) peak = Math.max(peak, Math.abs(sample));
          }
          return peak;
        },
        disconnect() {
          volume.disconnect(splitter);
          splitter.disconnect();
        },
      };
    },
    connect(node: AudioNode) {
      node.connect(input);
    },
    attach(audio: HTMLMediaElement) {
      const source = context.createMediaElementSource(audio);
      source.connect(input);
    },
    configure(settings: EqSettings, mode: ListenMode, level: number, smooth = true) {
      chain.configure(settings, smooth);
      const active = effectiveListenMode(settings.enabled, mode);
      let dryLevel = Number(active === "original");
      let wetLevel = 1 - dryLevel;
      if (active === "difference") {
        // Keep both sides of the subtraction at the same level. Allow headroom for positive EQ gains.
        const boost = settings.bands.slice(0, MAX_EQ_BANDS).reduce(
          (sum, band) => sum + Math.max(0, limitEq(band.gain, EQ_LIMITS.gain, 0)), 0,
        );
        const preampDb = limitEq(settings.preampDb, EQ_LIMITS.preampDb, 0);
        const scale = 0.5 * gainFromDb(-Math.max(0, boost + preampDb));
        dryLevel = -scale;
        wetLevel = scale;
      }
      configureParam(dry.gain, dryLevel, context, smooth);
      configureParam(wet.gain, wetLevel, context, smooth);
      configureParam(volume.gain, level, context, smooth);
    },
  };
}
