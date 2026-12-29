import { test } from "node:test";
import assert from "node:assert/strict";
import { groupAlbums, limitLines, matchesPreview, previewRows, rowState, summarize } from "../src/components/exportPreviewModel.ts";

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

const query = { destination: "all", category: "all", state: "all", needle: "" };

test("filters operate on the full plan regardless of pagination or identical accessory names", () => {
  const items = ["flac", "mp3", "opus"].flatMap(destination =>
    Array.from({length: 1000}, (_, i) => ({...item, destination, path: String(i), src_rel: String(i)})));
  const plan = { items, covers: [item, item] };
  const rows = previewRows(plan, "skip", t);
  const wanted = { destination: "opus", category: "audio", state: "create", needle: " 999 " };
  assert.deepEqual(rows.filter(r => matchesPreview(r, wanted, true)).map(r => r.id), [2999]);
  assert.equal(rows.filter(r => matchesPreview(r, { ...query, needle: "SIGNALS" }, true, "Night Signals")).length, 3002);
  assert.notEqual(rows[3000].id, rows[3001].id);
});

test("a blocked plan shows blocks and existing files without promising writes", () => {
  const rows = previewRows({ items: [{ ...item, errors: ["x"] }, existing, item, { ...item, path: "" }], covers: [] }, "overwrite", t);
  assert.deepEqual(rows.map(r => rowState(r, false)), ["blocked", "exists", "pending", "unavailable"]);
  assert.deepEqual(rows.map(r => rowState(r, true)), ["blocked", "replace", "create", "unavailable"]);
});

test("one line per track joins destinations whose folders and names differ", () => {
  const track = (track_id, destination, path, extra = {}) => ({ ...item, album_id: 1, track_id, destination, path, src_rel: `src/${track_id}.flac`, ...extra });
  const plan = {
    items: [
      track(1, "flac", "A (B)/X/Disc 1/01. 風 (Wind).flac"), track(2, "flac", "A (B)/X/Disc 2/01. Two.flac"),
      track(1, "mp3", "A/X/01. 風.mp3"), track(2, "mp3", "A/X/02. Two.mp3"),
      track(3, "mp3", "", { album_id: 2, errors: ["missing"] }),
    ],
    covers: [{ ...item, album_id: 1, path: "A (B)/X/cover.jpg" }, { ...item, album_id: 1, destination: "mp3", path: "A/X/cover.jpg" }],
    lrcs: [1, 2].map(n => ({ ...item, album_id: 1, path: `A (B)/X/Disc ${n}/01.lrc` })),
  };
  const [blocked, album] = groupAlbums(previewRows(plan, "skip", t));
  assert.equal(blocked.id, 2);
  assert.equal(blocked.blocked, true);
  assert.deepEqual(blocked.folders, {});
  assert.deepEqual(album.folders, { flac: "A (B)/X/", mp3: "A/X/" });
  assert.deepEqual(album.lines.map(l => [l.kind, l.section, Object.keys(l.cells)]), [
    ["track", "Disc 1/", ["flac", "mp3"]], ["track", "Disc 2/", ["flac", "mp3"]],
    ["cover", "", ["flac", "mp3"]], ["lrc", "Disc 1/", ["flac"]], ["lrc", "Disc 2/", ["flac"]],
  ]);
});

test("files that collide on the same path keep separate lines, and similar folder names stay apart", () => {
  const extra = { ...item, album_id: 1, path: "Album/a.pdf" };
  const [album] = groupAlbums(previewRows({ items: [], covers: [], extras: [extra, extra, { ...extra, path: "Album II/b.pdf" }] }, "skip", t));
  assert.equal(album.lines.length, 3);
  assert.equal(album.folders.flac, "");
});

test("the line limit spans albums and cuts a very long one", () => {
  const items = Array.from({ length: 10 }, (_, i) => ({ ...item, track_id: i, album_id: i < 4 ? 1 : 2, path: `${i}.flac` }));
  const albums = groupAlbums(previewRows({ items, covers: [] }, "skip", t));
  assert.deepEqual(limitLines(albums, 6).map(a => a.lines.length), [4, 2]);
  assert.deepEqual(limitLines(albums, 4).map(a => a.lines.length), [4]);
});
