import { test } from "node:test";
import assert from "node:assert/strict";
import { albumGenres, albumTags } from "../src/components/libraryAlbumTags.ts";

const tracks = [1,2,3].map(id => ({ id, tags: { TITLE: ["Indexed"], LABEL: ["Old"] } }));
test("distinguish missing, different and multi-value tags without flagging track numbers", () => {
  const { fields } = albumTags(tracks, { album_fields: ["LOCAL"], tags: {
    1: { label: ["A"], TRACKNUMBER: ["1"], LOCAL: ["A · B"], GENRE: ["Jazz"] },
    2: { LABEL: ["A"], TRACKNUMBER: ["2"], LOCAL: ["A", "B"], GENRE: ["Jazz"] },
    3: { TRACKNUMBER: ["3"], LOCAL: ["A", "B"], GENRE: ["Pop"] },
  } });
  const field = key => fields.find(f => f.key === key);
  assert.equal(field("LABEL").missing, 1);
  assert.equal(field("LOCAL").variants, 2);
  assert.equal(field("LOCAL").custom, true);
  assert.deepEqual(field("GENRE").majority, ["Jazz"]);
  assert.equal(field("TRACKNUMBER").warning, false);
  assert.equal(field("TITLE"), undefined);
});
test("unreadable copies retain indexed details without inventing tag differences", () => {
  const {rows,fields} = albumTags(tracks, {album_fields:[],tags:{1:{LABEL:["A"]},2:null,3:null}});
  assert.equal(rows[1].tags.TITLE[0], "Indexed");
  const field=fields.find(f=>f.key==="LABEL");
  assert.deepEqual([field.count,field.missing,field.unknown,field.warning,field.uniform],[1,0,2,false,false]);
});

test("genre coverage includes missing tracks and counts each shared genre once per track", () => {
  const genres = (...values) => albumGenres(values.map(GENRE => ({ tags: { GENRE } })));
  assert.deepEqual(genres(["Jazz", "Jazz"], [], []), []);
  assert.deepEqual(genres(["Jazz"], ["Pop"]), []);
  assert.deepEqual(genres(["Jazz", "Pop"], ["Pop", "Jazz"], ["Pop"]), [["Jazz", 2], ["Pop", 3]]);
});
