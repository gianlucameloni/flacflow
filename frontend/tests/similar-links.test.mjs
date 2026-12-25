import { test } from "node:test";
import assert from "node:assert/strict";
import { searchLink, similarCsv, similarKey } from "../src/components/similarLinks.ts";

const item = { local: [{ id: 8 }], id: "id-1", artist: "=Artist, \"A\"", album: "Früh & spät", detail: "", basis: "tracks", sources: ["listenbrainz"] };

test("search links encode names and follow the language", () => {
  assert.equal(searchLink("qobuz", item, "it"), "https://www.qobuz.com/it-it/search?q=%3DArtist%2C%20%22A%22%20Fr%C3%BCh%20%26%20sp%C3%A4t&i=boutique");
  assert.equal(searchLink("tidal", { ...item, artist: "A/B", album: "" }, "en"), "https://tidal.com/search/artists?q=A%2FB");
});

test("CSV quotes values, disarms formulas and marks each kind of link", () => {
  const csv = similarCsv({ artist: "Seed", album: "Album" }, [item], { [similarKey(item)]: { qobuz: "https://www.qobuz.com/x" } }, "en");
  const [header, row, end] = csv.split("\r\n");
  assert.equal(header.split(",").length, 19);
  assert.ok(row.startsWith("1,album,\"'=Artist, \"\"A\"\"\",Früh & spät,ListenBrainz,tracks,Seed,Album,id-1,true,1,https://www.qobuz.com/x,direct,"));
  assert.ok(row.endsWith(",search"));
  assert.equal(end, "");
});

test("Last.fm results without an ID keep their own links and source", () => {
  const first = { ...item, id: null, sources: ["lastfm"], artist: "A" };
  const second = { ...first, artist: "B" };
  const csv = similarCsv({ artist: "Seed" }, [first, second], { [similarKey(second)]: { tidal: "https://tidal.com/album/1" } }, "en");
  const [, a, b] = csv.split("\r\n");
  assert.ok(a.includes(",Last.fm,") && a.endsWith(",search"));
  assert.ok(b.endsWith("https://tidal.com/album/1,direct"));
});
