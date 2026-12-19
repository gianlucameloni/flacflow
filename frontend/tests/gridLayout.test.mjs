import { test } from "node:test";
import assert from "node:assert/strict";
import { EMPTY_LAYOUT, isColumnHidden, isMultiDisc, orderedColumnIds, tagColId, withHidden } from "../src/grid/layout.ts";

test("disc numbers from different albums do not make a multi-disc album", () => {
  const tracks = [{ album_id: 1, disc: null }, { album_id: 2, disc: 2 }];
  assert.equal(isMultiDisc(tracks), false);
  assert.equal(isMultiDisc([...tracks, { album_id: 1, disc: 2 }]), true);
});

test("explicit column choices survive a change of album and preserve saved widths", () => {
  const disc = tagColId("discnumber");
  const layout = { ...EMPTY_LAYOUT, widths: { [disc]: 100 } };
  assert.equal(isColumnHidden(layout, disc, false), true);
  assert.equal(isColumnHidden(layout, disc, true), false);
  const shown = withHidden(layout, disc, false);
  assert.equal(isColumnHidden(shown, disc, false), false);
  const hidden = withHidden(shown, disc, true);
  assert.equal(isColumnHidden(hidden, disc, true), true);
  assert.deepEqual(hidden.widths, { [disc]: 100 });
  assert.deepEqual(layout.hidden, []);
  assert.equal(isColumnHidden(layout, "_integrity"), true);
  assert.equal(isColumnHidden(withHidden(layout, "_integrity", false), "_integrity"), false);
});

test("saved order drops unavailable columns and appends new ones in default order", () => {
  const layout = { ...EMPTY_LAYOUT, order: ["tag:TITLE", "tag:OLD", "_file"] };
  assert.deepEqual(orderedColumnIds(layout, ["_file", "_path", "tag:TITLE", "tag:YEAR"]),
    ["tag:TITLE", "_file", "_path", "tag:YEAR"]);
});
