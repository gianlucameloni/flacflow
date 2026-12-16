import { test } from "node:test";
import assert from "node:assert/strict";
import { editionRows } from "../src/components/editionRows.ts";

const track = (number, disc = 1) => ({ number, disc, duration: 123, title: "Test" });

test("one local file 04 cannot be paired with 01 by index", () => {
  const fourth = track(4);
  const first = track(1);
  assert.deepEqual(editionRows([fourth], [first]), [{ left: fourth }, { right: first }]);
});

test("ambiguous numbers stay unpaired, independent discs remain distinct", () => {
  const rows = editionRows([track(1), track(1, 2)], [track(1), track(1), track(1, 2)]);
  assert.equal(rows.length, 4);
  assert.equal(rows[0].right, undefined);
  assert.equal(rows[1].right.disc, 2);
});

test("server alignment wins even when there is no remote match", () => {
  const local = [{ ...track(4), id: 8 }];
  const rows = editionRows(local, [track(4)], [{ local_id: 8, remote_index: null, verified: false, reason: "unmatched" }]);
  assert.equal(rows.length, 2);
});
