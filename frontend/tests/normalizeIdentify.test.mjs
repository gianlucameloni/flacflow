import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

// Load the TSX through the project's compiler, with no socket, watcher or browser.
const server = await createServer({
  configFile: false, server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true }, logLevel: "silent",
});
const { automaticReference, declaredTotal, identifier, missingOnlineTags } = await server
  .ssrLoadModule("/src/components/normalize/Identify.tsx").finally(() => server.close());

test("a single observed file cannot stand for a declared album", () => {
  const local = [{ disc: 1, tags: { TRACKNUMBER: ["04/13"] }, original_tags: {} }];
  assert.equal(declaredTotal(local), 13);
  assert.equal(declaredTotal([{ disc: 1, tags: {}, original_tags: { TOTALTRACKS: ["7"] } }]), 7);
  assert.equal(declaredTotal([{ disc: 1, tags: {}, original_tags: {} }]), null);
});

test("disc totals are added exactly once and incomplete or contradictory declarations stay unknown", () => {
  const tracks = Array.from({ length: 100 }, (_, i) => ({
    disc: 1 + Math.floor(i / 25), tags: { DISCTOTAL: ["4"], TRACKTOTAL: ["25"] }, original_tags: {},
  }));
  assert.equal(declaredTotal(tracks), 100);
  assert.equal(declaredTotal(tracks.slice(0, 75)), null);
  tracks[1].tags.TRACKTOTAL = ["24"];
  assert.equal(declaredTotal(tracks), null);
});

test("only catalog identifiers survive manual URL input", () => {
  assert.equal(identifier("https://music.apple.com/jp/album/a/1273975257?i=123"), "itunes:1273975257");
  assert.equal(identifier("https://www.discogs.com/release/123-Album?session=ignored"), "discogs:123");
  assert.equal(identifier("https://music.apple.com.example.org/jp/album/a/1273975257"), null);
  assert.equal(identifier("https://invalid@www.discogs.com/release/123"), null);
  assert.equal(identifier("123"), null);
});

test("automatic selection requires a unique verified edition and respects saved decisions", () => {
  const candidate = { id: "itunes:1", confidence: "full", tracks: 13, aligned_tracks: 13, verified_tracks: 13 };
  const lookup = { observed_tracks: 13, declared_tracks: 13, errors: [], chosen: candidate.id, confirmed: true,
    release_candidates: [candidate, { id: "itunes:2", confidence: "low", tracks: 18 }] };
  assert.equal(automaticReference(lookup, 13), candidate.id);
  for (const patch of [
    { saved_release: "itunes:3" }, { errors: [{}] }, { declared_tracks: 18 }, { observed_tracks: 1 },
    { release_candidates: [candidate, { ...candidate, id: "itunes:2" }] },
    { release_candidates: [{ ...candidate, verified_tracks: 1 }] },
    { release_candidates: [{ ...candidate, reasons: ["date_conflict"] }] },
  ]) assert.equal(automaticReference({ ...lookup, ...patch }, 13), null);
});

test("lookup advice counts only outstanding gaps with an online action", () => {
  const missing = (tag) => ({ key: "tag_missing:" + tag,
    action: { secondary: [{ type: "review", review_kind: "online_fill", tag }] } });
  const album = {findings: [
    missing("DATE"), missing("DATE"), { ...missing("GENRE"), dismissed: true },
    {key:"tag_missing:TRACKNUMBER"}, missing("LABEL"),
  ]};
  const tracks = [{tags:{DATE:["2019"], LABEL:["Studio"]}}, {tags:{DATE:[" "], LABEL:["Studio"]}}];
  assert.deepEqual(missingOnlineTags({album,tracks}), [{tag:"DATE",n:1}]);
  assert.deepEqual(missingOnlineTags({album,tracks:tracks.slice(0,1)}), []);
});
