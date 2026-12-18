import assert from "node:assert/strict";
import test from "node:test";
import {
  artistInitial, catalogOptions, filterInitials, matchesDetails,
  countSelectedInside,
  filterCatalogAlbums,
  folderSelectionState,
  groupCatalogAlbums,
  pruneSelectedFolders,
  toggleFolderInSelection,
} from "../src/components/sourceCatalogModel.ts";

const makeAlbum = (overrides = {}) => ({
  path: "Store/Artist/Album",
  name: "Album",
  parent_rel: "Store/Artist",
  store: "Store",
  artist: "Artist",
  artist_sort: "Artist",
  album: "Album",
  date: "2020",
  year: 2020,
  genres: ["Rock"],
  from_tags: true,
  track_count: 10,
  disc_count: 1,
  size: 100_000,
  mtime_ns: 1000,
  modified_at: "2026-01-01T00:00:00Z",
  source_kind: "lossless",
  hi_res: false,
  format_label: "FLAC 16/44.1",
  format_rank: 2204,
  sample_rate: 44100,
  bit_depth: 16,
  bitrate: null,
  codec: "flac",
  cover_rel: null,
  state: "inbox",
  reason: null,
  auto: null,
  ...overrides,
});

const labels = { unknownArtist: "Unknown", rootFolder: "Source" };

test("groups albums by artist and orders each artist's discography by year when sorting by artist", () => {
  const albums = [
    makeAlbum({ path: "B/Later", artist: "Beta", artist_sort: "Beta", album: "Later", year: 2024 }),
    makeAlbum({ path: "A/New", artist: "Alpha", artist_sort: "Alpha", album: "New", year: 2023 }),
    makeAlbum({ path: "A/Old", artist: "Alpha", artist_sort: "Alpha", album: "Old", year: 2018 }),
    makeAlbum({ path: "U/NoArt", artist: "", artist_sort: "", album: "NoArt", year: null }),
  ];

  const asc = groupCatalogAlbums(albums, "artist", "artist", "asc", labels);
  assert.deepEqual(
    asc.map((g) => g.label),
    ["Alpha", "Beta", "Unknown"],
  );
  assert.deepEqual(
    asc[0].albums.map((a) => a.album),
    ["Old", "New"],
  );

  const desc = groupCatalogAlbums(albums, "artist", "artist", "desc", labels);
  assert.deepEqual(
    desc.map((g) => g.label),
    ["Beta", "Alpha", "Unknown"],
  );
});

test("flat mode sorts globally by year and quality with missing dates always last", () => {
  const albums = [
    makeAlbum({ path: "a", album: "A", year: null, format_rank: 1320, source_kind: "lossy" }),
    makeAlbum({ path: "b", album: "B", year: 2019, format_rank: 3336, hi_res: true }),
    makeAlbum({ path: "c", album: "C", year: 2024, format_rank: 2204 }),
  ];

  const byDateDesc = groupCatalogAlbums(albums, "none", "date", "desc", labels);
  assert.deepEqual(
    byDateDesc[0].albums.map((a) => a.album),
    ["C", "B", "A"],
  );

  const byDateAsc = groupCatalogAlbums(albums, "none", "date", "asc", labels);
  assert.deepEqual(
    byDateAsc[0].albums.map((a) => a.album),
    ["B", "C", "A"],
  );

  const byQualityDesc = groupCatalogAlbums(albums, "none", "quality", "desc", labels);
  assert.deepEqual(
    byQualityDesc[0].albums.map((a) => a.album),
    ["B", "C", "A"],
  );
});

test("filters albums by status, format, genre and search query", () => {
  const albums = [
    makeAlbum({ path: "1", artist: "Aria Nova", album: "Spectrum", hi_res: true, genres: ["Ambient"], state: "inbox" }),
    makeAlbum({ path: "2", artist: "Lena Moss", album: "Paper Boats", source_kind: "lossy", genres: ["Folk"], state: "attention" }),
    makeAlbum({ path: "3", artist: "Old", album: "Hidden", genres: ["Ambient"], state: "deferred" }),
  ];

  assert.equal(filterCatalogAlbums(albums, { search: "", status: "active", format: "all", genre: "" }).length, 2);
  assert.equal(filterCatalogAlbums(albums, { search: "", status: "held", format: "all", genre: "" }).length, 1);
  assert.deepEqual(
    filterCatalogAlbums(albums, { search: "", status: "active", format: "hires", genre: "" }).map((a) => a.path),
    ["1"],
  );
  assert.deepEqual(
    filterCatalogAlbums(albums, { search: "paper", status: "active", format: "lossy", genre: "Folk" }).map((a) => a.path),
    ["2"],
  );
});

test("hierarchical folder selection prunes children and reports covered/indeterminate states", () => {
  assert.deepEqual(
    pruneSelectedFolders(["Acquisti/A/1", "Acquisti/A", "Acquisti/B/2"]),
    ["Acquisti/A", "Acquisti/B/2"],
  );

  const sel = toggleFolderInSelection(["Acquisti/A/1", "Acquisti/A/2"], "Acquisti/A");
  assert.deepEqual(sel, ["Acquisti/A"]);

  assert.equal(folderSelectionState("Acquisti/A", sel), "selected");
  assert.equal(folderSelectionState("Acquisti/A/1", sel), "covered");
  assert.equal(folderSelectionState("Acquisti", sel), "indeterminate");
  assert.equal(countSelectedInside("Acquisti", sel), 1);
  assert.equal(folderSelectionState("Other", sel), "none");
});

test("artist initials follow sort tags, fold accents and separate numbers, symbols and other scripts", () => {
  const artists = [" Édith", "e\u0301cho", "3 Doors Down", "!Bang", "東京", "   "].map(artist => ({ artist }));
  assert.deepEqual(artists.map(artistInitial), ["E", "E", "0–9", "#", "other", "unknown"]);
  assert.equal(artistInitial(makeAlbum({ artist: "The Cure", artist_sort: "Cure, The" })), "C");
  assert.deepEqual(filterInitials(artists, ["E", "#"]), [artists[0], artists[1], artists[3]]);
  assert.equal(filterInitials(artists, []), artists);
});

test("folder, year and codec filters combine across albums and standalone items", () => {
  const album = makeAlbum();
  const cue = { parent_rel: "Store/Artist", year: 2020, artist: "Édith" };
  const root = { parent_rel: "", year: null, artist: "" };
  const filters = { store: "Store", year: "2020", codec: "" };
  assert.deepEqual(catalogOptions([album], [cue, root]), {
    stores: ["", "Store"], years: [2020, null], codecs: ["flac"],
  });
  assert.equal(matchesDetails(cue, filters), true);
  assert.equal(matchesDetails(root, { store: "/", year: "unknown", codec: "" }), true);
  assert.equal(matchesDetails(cue, { ...filters, codec: "flac" }), false);
  assert.equal(matchesDetails(album, { ...filters, codec: "flac" }), true);
  assert.equal(matchesDetails(album, { ...filters, year: "2021" }), false);
  assert.equal(matchesDetails(album, { ...filters, store: "Other" }), false);
});
