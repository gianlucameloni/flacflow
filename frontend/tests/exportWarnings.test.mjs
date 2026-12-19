import { test } from "node:test";
import assert from "node:assert/strict";
import { runOutcomeWarnings } from "../src/components/exportWarnings.ts";

test("a run with no post-export reports has no warnings", () => {
  assert.equal(runOutcomeWarnings({}), 0);
  assert.equal(runOutcomeWarnings({ media_servers: null, hooks: null, replaygain: null }), 0);
});

test("each failed server or hook counts once and ReplayGain warnings count as a group", () => {
  const run = {
    media_servers: { servers: [{ ok: false }, { ok: true }, { ok: false }] },
    hooks: { hooks: [{ status: "ok" }, { status: "error" }] },
    replaygain: { warnings: [] },
  };
  assert.equal(runOutcomeWarnings(run), 3);
  run.replaygain.warnings.push("first", "second");
  assert.equal(runOutcomeWarnings(run), 4);
});
