/// <reference lib="webworker" />

import { spectrumAnalyzer, type SpectrumGrid, type SpectrumTile } from "./spectrum";

const worker = self as unknown as DedicatedWorkerGlobalScope;
let analyze: ReturnType<typeof spectrumAnalyzer> | null = null;
worker.onmessage = ({ data }: MessageEvent<{ grid: SpectrumGrid } | SpectrumTile>) => {
  if ("grid" in data) {
    analyze = spectrumAnalyzer(data.grid);
  } else if (analyze) {
    const planes = analyze(data);
    worker.postMessage(planes, planes.map((plane) => plane.buffer));
  }
};
