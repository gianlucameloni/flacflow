// ITU-R BS.1770 K weighting. Derive both biquads at the decoded passage rate.
function weighting(rate: number) {
  function stage(k: number, q: number, b0: number, b1: number, b2: number) {
    const d = 1 + k / q + k * k;
    const a1 = (2 * (k * k - 1)) / d;
    const a2 = (1 - k / q + k * k) / d;
    let s1 = 0,
      s2 = 0;
    return (x: number) => {
      const y = b0 * x + s1;
      s1 = b1 * x - a1 * y + s2;
      s2 = b2 * x - a2 * y;
      return y;
    };
  }
  const k = Math.tan((Math.PI * 1681.974450955533) / rate);
  const q = 0.7071752369554196;
  const h = 10 ** (3.999843853973347 / 20);
  const m = h ** 0.4996667741545416;
  const d = 1 + k / q + k * k;
  const shelf = stage(k, q, (h + (m * k) / q + k * k) / d, (2 * (k * k - h)) / d, (h - (m * k) / q + k * k) / d);
  const highPass = stage(Math.tan((Math.PI * 38.13547087602444) / rate), 0.5003270373238773, 1, -2, 1);
  return (x: number) => highPass(shelf(x));
}

/** Integrated loudness of a mono/stereo passage. Silence has no matchable level. */
export function passageLufs(buffer: AudioBuffer, first: number, frames: number): number | null {
  return integratedLufs(blockEnergies(buffer, first, frames));
}

type SampleSource = Pick<AudioBuffer, "sampleRate" | "numberOfChannels" | "getChannelData">;

export function blockEnergies(buffer: SampleSource, first: number, frames: number) {
  const rate = buffer.sampleRate;
  const blocks = new Float64Array(Math.floor((frames * 10) / rate));
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const filter = weighting(rate);
    const samples = buffer.getChannelData(c);
    // Warm up the filters with available lead-in, but gate only the audible loop.
    for (let i = Math.max(0, first - rate); i < first; i++) filter(samples[i]!);
    let pos = first;
    for (let j = 0; j < blocks.length; j++) {
      const end = first + Math.round(((j + 1) * rate) / 10);
      let energy = 0;
      const count = end - pos;
      while (pos < end) energy += filter(samples[pos++]!) ** 2;
      blocks[j] = blocks[j]! + energy / count;
    }
  }
  return blocks;
}

export function integratedLufs(blocks: Float64Array) {
  // 400 ms windows, 75% overlap. Absolute gate at -70 LUFS, relative at -10 LU.
  const powers: number[] = [];
  for (let i = 3; i < blocks.length; i++) {
    const power = (blocks[i]! + blocks[i - 1]! + blocks[i - 2]! + blocks[i - 3]!) / 4;
    if (power > 10 ** ((-70 + 0.691) / 10)) powers.push(power);
  }
  if (!powers.length) return null;
  const mean = (a: number[]) => a.reduce((sum, n) => sum + n, 0) / a.length;
  const threshold = mean(powers) / 10;
  return -0.691 + 10 * Math.log10(mean(powers.filter((power) => power > threshold)));
}
