import test from "node:test";
import assert from "node:assert/strict";
import { albumsByArtist } from "../src/albumOrder.ts";

test("group purchases across stores without changing the export queue", () => {
  const albums = [
    { artist: "A", name: "Vol 10", folder_rel: "Qobuz", id: 1 },
    { artist: "B", name: "Other", id: 2 },
    { artist: " a ", name: "Vol 2", folder_rel: "Tidal", id: 3 },
    { artist: "A", name: "Vol 2", folder_rel: "Qobuz", id: 4, version_status: "excluded" },
  ];
  const ids = (rows) => rows.map(a => a.id);
  assert.deepEqual(ids(albumsByArtist(albums)), [4, 3, 1, 2]);
  assert.deepEqual(ids(albumsByArtist(albums.filter(a => !a.version_status))), [3, 1, 2]);
  assert.deepEqual(ids(albums), [1, 2, 3, 4]);
});
