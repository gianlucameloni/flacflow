import fs from "node:fs";

/** What the global setup publishes to the tests (through a JSON file named by an env var). */
export interface E2EState {
  baseURL: string;
  root: string;
  source: string;
  exportFlac: string;
  exportMp3: string;
  exportPhone: string;
  archive: string;
  reference: string;
  lrclibUrl: string;
  /** requests the LRCLIB stub received, newest last (the tests may inspect and clear it) */
  stubLog: string;
}

export function readState(): E2EState {
  const p = process.env.FLACFLOW_E2E_STATE;
  if (!p) throw new Error("FLACFLOW_E2E_STATE is not set: the global setup did not run");
  return JSON.parse(fs.readFileSync(p, "utf8")) as E2EState;
}
