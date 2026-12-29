import { test } from "node:test";
import assert from "node:assert/strict";
import { diffTags } from "../src/components/exportTagDiff.ts";

const changes = ({ tags }) => Object.fromEntries(tags.map(tag => [tag.key, tag.change]));

test("names in another case and combined track numbers are the same tag", () => {
  const split = diffTags({ title: ["A"], TrackNumber: ["1/13"] }, { TITLE: ["A"], TRACKNUMBER: ["1"], TRACKTOTAL: ["13"] });
  assert.deepEqual(changes(split), { TITLE: "same", TRACKNUMBER: "same", TRACKTOTAL: "same" });
  assert.deepEqual(split.dropped, []);
  assert.equal(split.different, 0);
  const joined = diffTags({ DISCNUMBER: ["1"], DISCTOTAL: ["2"] }, { DISCNUMBER: ["1/2"] });
  assert.deepEqual(changes(joined), { DISCNUMBER: "same" });
  assert.deepEqual(joined.dropped, []);
});

test("added, changed and dropped tags keep their values and a readable order", () => {
  const diff = diffTags(
    { COMMENT: ["Shop"], TITLE: ["風"], ARTISTS: ["A; B"] },
    { ISRC: ["X"], ARTISTS: ["A", "B"], TITLE: ["風 (Wind)"] },
  );
  assert.deepEqual(diff.tags.map(tag => tag.key), ["TITLE", "ARTISTS", "ISRC"]);
  assert.deepEqual(diff.tags[0], { key: "TITLE", values: ["風 (Wind)"], change: "changed", before: ["風"] });
  assert.deepEqual(changes(diff), { TITLE: "changed", ARTISTS: "changed", ISRC: "added" });
  assert.deepEqual(diff.dropped, [{ key: "COMMENT", values: ["Shop"] }]);
  assert.equal(diff.different, 3);
});

test("pending gain values are not reported as dropped", () => {
  const source = { REPLAYGAIN_TRACK_GAIN: ["-7 dB"], R128_TRACK_GAIN: ["1"] };
  assert.deepEqual(diffTags(source, {}, true).dropped, []);
  assert.equal(diffTags(source, {}, false).dropped.length, 2);
});
