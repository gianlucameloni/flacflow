import { test } from "node:test";
import assert from "node:assert/strict";
import { alignment, moved, musical } from "../src/components/trackAlignment.ts";

function track(id, title, number = id) {
  return { id, title, number, disc: 1, duration: 180, tags: {}, target: null, reason: "unmatched" };
}

test("right-only tracks stay between their neighbors and a shift alone is not a musical difference", () => {
  const left = [track(1, "Opening"), track(2, "Finale")].map((t, i) => ({...t, target: i ? 5 : 3, reason:"audio"}));
  const right = [track(3, "Opening", 1), track(4, "Bonus", 2), track(5, "Finale", 3)];
  const rows = alignment({left, right}, {1:3, 2:5}, new Set());
  assert.deepEqual(rows.map(row => row.b.id), [3,4,5]);
  assert.equal(rows[1].status, "extra");
  assert.ok(moved(rows[2]));
  assert.equal(musical(rows[2]), false);
});

test("dismissal and explicit pairing override hints and never duplicate a target", () => {
  const left = [{...track(1, "Ocean (Live)"), comparison:{id:3, reason:"alternate"}}, track(2, "Wave")];
  const data = {left, right:[track(3, "Ocean")]};
  assert.equal(alignment(data, {}, new Set())[0].suggested, true);
  const dismissed = alignment(data, {1:null}, new Set([1]));
  assert.deepEqual(dismissed.map(r => r.status), ["uncertain", "extra", "uncertain"]);
  const manual = alignment(data, {2:3}, new Set([2]));
  assert.deepEqual(manual.map(r => r.status), ["uncertain", "manual"]);
  assert.equal(manual.filter(r => r.b).length, 1);
});

test("conflicting IDs stay under review on both sides", () => {
  const left = [{...track(1, "Song"), reason:"uncertain"}];
  const right = [{...track(2, "Song"), review:true}];
  assert.deepEqual(alignment({left,right}, {}, new Set()).map(r => r.status), ["uncertain","uncertain"]);
});
