import { dynamics, type WindowSamples } from "./listeningDynamics";
self.onmessage = ({ data }: MessageEvent<WindowSamples>) => self.postMessage(dynamics(data));
