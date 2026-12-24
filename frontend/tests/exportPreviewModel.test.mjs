import { test } from "node:test";
import assert from "node:assert/strict";
import { previewRows, summarize } from "../src/components/exportPreviewModel.ts";

const item = { destination: "flac", errors: [], exists: false, path: "01.flac" };
const existing = { ...item, exists: true };
const t = key => key;

test("count planned audio per output independently of shared accessories", () => {
  const tracks = Array.from({ length: 12 }, (_, i) => ({ ...item, exists: i < 10, path: String(i) }));
  const plan = {
    items: [...tracks, ...tracks.map(row => ({ ...row, destination: "opus", exists: false }))],
    covers: [existing, { ...item, shared: true, destination: "opus" }],
    playlists: [{ ...item, destination: "opus" }],
  };
  for (const policy of ["skip", "overwrite"]) {
    const rows = previewRows(plan, policy, t);
    assert.equal(rows.length, 27);
    const { groups, existingAudio, existing } = summarize(rows);
    const action = policy === "skip" ? "skip" : "replace";
    assert.equal(existingAudio, 10);
    assert.equal(existing, 11);
    assert.deepEqual(groups.get("flac"), { audio: { create: 2, [action]: 10 }, extras: { [action]: 1 } });
    assert.deepEqual(groups.get("opus"), { audio: { create: 12 }, extras: { shared: 1, create: 1 } });
  }
});

test("global errors have no file row and an existing blocked row is not a replacement", () => {
  const rows = previewRows({
    errors: ["global"], items: [{ ...existing, errors: ["one", "two"] }, { ...item, path: "" }], covers: [],
  }, "overwrite", t);
  const summary = summarize(rows);
  assert.equal(summary.errors, 1);
  assert.equal(summary.existingAudio, 1);
  assert.deepEqual(summary.groups.get("flac").audio, { blocked: 1, unavailable: 1 });
});

test("filters operate on the full plan regardless of pagination or identical accessory names", async () => {
  const { matchesPreview } = await import("../src/components/exportPreviewModel.ts");
  const items = ["flac", "mp3", "opus"].flatMap(destination =>
    Array.from({length: 1000}, (_, i) => ({...item, destination, path: String(i), src_rel: String(i)})));
  const plan = { items, covers: [item, item] };
  const rows = previewRows(plan, "skip", t);
  const hits = rows.filter(r => matchesPreview(r, "opus", "audio", "create", "all", "999"));
  assert.deepEqual(hits.map(r => r.id), [2999]);
  assert.notEqual(rows[3000].id, rows[3001].id);
});
