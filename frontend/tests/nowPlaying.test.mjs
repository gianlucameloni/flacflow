import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

// The recorder imports the API client: load it with stand-ins.
const source = fs.readFileSync(new URL("../src/audio/sharedListening.ts", import.meta.url), "utf8")
  .replace(/^import .*$/gm, "");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const prelude = "const { api } = globalThis.nowPlayingTest; const isLibraryPlayItem = (i) => !!i?.libraryId; const useSyncExternalStore = () => false;\n";
const calls = [];
globalThis.nowPlayingTest = { api: {
  libraryNowPlaying: async (body) => { calls.push(body.track_id); },
  libraryListeningReport: async () => {},
} };
const { createListeningRecorder } = await import("data:text/javascript;base64," + Buffer.from(prelude + js).toString("base64"));

function player(t, options = { enabled: false, scrobbling: true, generation: 1 }, selected) {
  let clock = 0;
  t.mock.method(performance, "now", () => clock * 1000);
  calls.length = 0;
  const recorder = createListeningRecorder((id) => options[id] ?? options, () => {}, selected);
  const audio = { currentTime: 0, duration: 200, seeking: false, playbackRate: 1 };
  return {
    recorder, audio,
    play(id, seconds) {
      for (let i = 0; i <= seconds * 4; i += 1) {
        recorder.sample(audio, { libraryId: id, duration: 200 });
        clock += 0.25;
        audio.currentTime += 0.25;
      }
    },
    wait(seconds) { clock += seconds; },
  };
}

test("announce once after a few seconds and ignore quick skips", (t) => {
  const p = player(t);
  p.play(1, 1);
  p.recorder.finish();
  p.play(2, 20);
  assert.deepEqual(calls, [2]);
});

test("announce again after a long pause but not after every seek", (t) => {
  const p = player(t);
  p.play(1, 5);
  p.recorder.suspend();
  p.play(1, 5);
  assert.deepEqual(calls, [1]);
  p.recorder.suspend();
  p.wait(60);
  p.play(1, 5);
  assert.deepEqual(calls, [1, 1]);
});

test("stay silent when only shared history is on", (t) => {
  const p = player(t, { enabled: true, scrobbling: false, generation: 1 });
  p.play(1, 10);
  assert.deepEqual(calls, []);
});

test("switching listeners does not announce a silent listener's track after resume", (t) => {
  let selected = 2;
  const p = player(t, {
    1: { enabled: false, scrobbling: true, generation: 1 },
    2: { enabled: false, scrobbling: false, generation: 1 },
  }, () => selected);
  p.play(4, 1);
  p.recorder.suspend();
  selected = 1;
  p.play(4, 5);
  assert.deepEqual(calls, []);
  p.recorder.finish();
  p.play(4, 1);
  selected = 2;
  p.play(4, 5);
  assert.deepEqual(calls, [4]);
});
