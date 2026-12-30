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

const policy = {
  groups: { artistic: ["CHOIR"], technical: ["PRODUCER"], identifiers: ["ISRC"],
    albumTags: ["LABEL", "GENRE"], trackTags: ["TITLE"] },
  required: ["TITLE"], recommended: ["LABEL"], credits: ["CHOIR", "PRODUCER"],
};

test("a choir on 12 of 15 tracks is an optional artistic credit with eight distinct lists", () => {
  const songs = Array.from({ length: 15 }, (_, i) => ({ id: i + 1, tags: {} }));
  let n = 0;
  const tags = Object.fromEntries(songs.map(({ id }) =>
    [id, [7, 8, 12].includes(id) ? {} : { CHOIR: ["Choir " + n++ % 8] }]));
  const field = albumTags(songs, { policy, tags, album_fields: [] }).fields.find(f => f.key === "CHOIR");
  assert.deepEqual([field.category, field.custom, field.count, field.missing, field.variants, field.warning, field.note],
    ["artistic", false, 12, 3, 8, false, false]);
});

test("schema scope and obligations are independent of tag category and unknown reads", () => {
  const metadata = { album_fields: ["LOCAL"], policy: { ...policy, required: ["TITLE", "CHOIR", "ABSENT"] },
    tags: { 1: { LOCAL: ["A"], LABEL: ["Label"], TITLE: ["A"], GENRE: ["Jazz"], CHOIR: ["C"] },
      2: { LOCAL: ["B"], TITLE: ["B"], GENRE: ["Pop"] }, 3: null } };
  const { fields } = albumTags(tracks, metadata);
  const get = key => fields.find(f => f.key === key);
  assert.deepEqual(fields.filter(f => f.warning).map(f => f.key).sort(), ["ABSENT", "CHOIR", "LOCAL"]);
  assert.equal(get("ABSENT").missing, 2);
  assert.equal(get("CHOIR").category, "artistic");
  assert.equal(get("LOCAL").custom, true);
  assert.equal(get("LABEL").note, true);
  assert.equal(get("TITLE").unknown, 1);
  assert.equal(albumTags(tracks, { ...metadata, tags: {} }).fields.some(f => f.warning || f.note), false);
});
