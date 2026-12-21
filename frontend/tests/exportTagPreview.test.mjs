import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const server = await createServer({
  configFile: false,
  server: { middlewareMode: true, watch: null, ws: false },
  optimizeDeps: { noDiscovery: true },
});
const { buildDiskPreview, frameForTag, INTL_PRESETS } = await server.ssrLoadModule("/src/components/exportTagPreviewModel.ts");
await server.close();

test("frameForTag maps Vorbis, ID3v2 and MP4 container labels accurately", () => {
  assert.equal(frameForTag("TITLE", "flac"), "Vorbis");
  assert.equal(frameForTag("ARTIST", "mp3", "2.4"), "TPE1");
  assert.equal(frameForTag("ARTISTS", "mp3", "2.3"), "TXXX:ARTISTS");
  assert.equal(frameForTag("TITLE", "m4a"), "©nam");
  assert.equal(frameForTag("TITLE_ORIGINAL", "m4a"), "----:TITLE_ORIGINAL");
});

test("buildDiskPreview combines intl_titles and artist_mode on bilingual collaborations", () => {
  const flac = buildDiskPreview({
    config: {
      intl_titles: "intl_keep",
      artist_mode: "credit_list",
      template: "{artist}/{album}/{track:02}. {title}",
    },
    ext: "flac",
    sampleId: "collab",
  });
  const byKey = Object.fromEntries(flac.tags.map((r) => [r.key, r.values]));
  assert.deepEqual(byKey.ARTIST, ["Kazuma Jinnouchi, RADWIMPS"]);
  assert.deepEqual(byKey.ARTISTS, ["Kazuma Jinnouchi", "RADWIMPS"]);
  assert.deepEqual(byKey.ARTIST_ORIGINAL, ["陣内一真, RADWIMPS"]);
  assert.deepEqual(byKey.TITLE, ["Suzume (feat. Toaka)"]);
  assert.deepEqual(byKey.TITLE_ORIGINAL, ["すずめ (feat. 十明)"]);
  assert.equal(flac.path, "Kazuma Jinnouchi, RADWIMPS/Suzume/04. Suzume (feat. Toaka).flac");
  assert.deepEqual(flac.warnings, []);
});

test("ID3v2.3 joins ARTISTS with artist_separator and warns when separator is empty", () => {
  const withoutSep = buildDiskPreview({
    config: {
      intl_titles: "intl",
      artist_mode: "credit_list",
      artist_separator: "",
      template: "{artist}/{album}/{track:02}. {title}",
    },
    ext: "mp3",
    id3Version: "2.3",
    sampleId: "collab",
  });
  assert.equal(withoutSep.tags.some((r) => r.key === "ARTISTS"), false);
  assert.deepEqual(withoutSep.warnings, ["id3_separator_missing"]);

  const withSep = buildDiskPreview({
    config: {
      intl_titles: "intl",
      artist_mode: "credit_list",
      artist_separator: "; ",
      template: "{artist}/{album}/{track:02}. {title}",
    },
    ext: "mp3",
    id3Version: "2.3",
    sampleId: "collab",
  });
  assert.deepEqual(withSep.tags.find((r) => r.key === "ARTISTS")?.values, ["Kazuma Jinnouchi; RADWIMPS"]);
  assert.deepEqual(withSep.warnings, []);
});

test("single-script band never emits _ORIGINAL or _INTL tags and keeps internal comma", () => {
  const mono = buildDiskPreview({
    config: {
      intl_titles: "intl_keep",
      artist_mode: "credit_list",
      template: "{artist}/{album}/{track:02}. {title}",
    },
    ext: "flac",
    sampleId: "mono",
  });
  assert.equal(mono.monolingual, true);
  assert.deepEqual(mono.tags.find((r) => r.key === "ARTIST")?.values, ["Earth, Wind & Fire"]);
  assert.deepEqual(mono.tags.find((r) => r.key === "ARTISTS")?.values, ["Earth, Wind & Fire"]);
  assert.equal(mono.tags.some((r) => r.key.endsWith("_ORIGINAL") || r.key.endsWith("_INTL")), false);
  assert.deepEqual(INTL_PRESETS, ["intl_keep", "compose", "keep", "off"]);
});
