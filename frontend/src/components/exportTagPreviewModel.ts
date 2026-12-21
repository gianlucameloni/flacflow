import type { DestinationConfig, EncoderProfile, IntlTitleMode } from "../api/types";

export type SampleId = "default" | "collab" | "mono";

export interface PreviewSample {
  id: SampleId;
  orig: {
    artist: string;
    artists: string[];
    album: string;
    title: string;
    year: string;
    track: string;
  };
  intl: {
    artist: string;
    artists: string[];
    album: string;
    title: string;
  };
}

export const INTL_PRESETS = ["intl_keep", "compose", "keep", "off"] as const;

export const PREVIEW_SAMPLES: Record<SampleId, PreviewSample> = {
  default: {
    id: "default",
    orig: {
      artist: "ロクデナシ",
      artists: ["ロクデナシ"],
      album: "六花",
      title: "風",
      year: "2024",
      track: "01",
    },
    intl: {
      artist: "Rokudenashi", // i18n-ignore
      artists: ["Rokudenashi"], // i18n-ignore
      album: "Frozen Flower", // i18n-ignore
      title: "Wind", // i18n-ignore
    },
  },
  collab: {
    id: "collab",
    orig: {
      artist: "陣内一真, RADWIMPS", // i18n-ignore
      artists: ["陣内一真", "RADWIMPS"],
      album: "すずめの戸締まり",
      title: "すずめ (feat. 十明)", // i18n-ignore
      year: "2022",
      track: "04",
    },
    intl: {
      artist: "Kazuma Jinnouchi, RADWIMPS", // i18n-ignore
      artists: ["Kazuma Jinnouchi", "RADWIMPS"], // i18n-ignore
      album: "Suzume", // i18n-ignore
      title: "Suzume (feat. Toaka)", // i18n-ignore
    },
  },
  mono: {
    id: "mono",
    orig: {
      artist: "Earth, Wind & Fire", // i18n-ignore
      artists: ["Earth, Wind & Fire"], // i18n-ignore
      album: "All ’n All", // i18n-ignore
      title: "Fantasy", // i18n-ignore
      year: "1977",
      track: "03",
    },
    intl: {
      artist: "",
      artists: [],
      album: "",
      title: "",
    },
  },
};

export interface DiskTagRow {
  key: string;
  frame: string;
  values: string[];
  kind: "primary" | "orig" | "normal";
}

export type DiskPreviewWarning = "intl_off" | "id3_separator_missing";

export interface DiskPreviewResult {
  tags: DiskTagRow[];
  path: string;
  warnings: DiskPreviewWarning[];
  monolingual: boolean;
}

export function frameForTag(key: string, ext: string, id3Version?: EncoderProfile["id3_version"]): string {
  const fileExt = ext === "flac_lite" ? "flac" : ext;
  if (fileExt === "mp3" || id3Version) {
    const map: Record<string, string> = { ARTIST: "TPE1", ALBUM: "TALB", TITLE: "TIT2" };
    return map[key] ?? `TXXX:${key}`;
  }
  if (fileExt === "m4a") {
    const map: Record<string, string> = { ARTIST: "©ART", ALBUM: "©alb", TITLE: "©nam" };
    return map[key] ?? `----:${key}`;
  }
  return "Vorbis"; // i18n-ignore
}

function projectField(orig: string, intl: string, mode: IntlTitleMode, fmt: string) {
  if (!intl || intl === orig) return { main: orig, original: "", intl: "" };
  const isCompose = mode.startsWith("compose");
  const isIntl = mode.startsWith("intl");
  const keepIntl = ["keep", "compose_keep", "off_both", "intl_both", "compose_both"].includes(mode);
  const keepOrig = ["intl_keep", "off_both", "intl_both", "compose_both"].includes(mode);
  const main = isCompose
    ? fmt.replace("{original}", orig).replace("{international}", intl)
    : isIntl
      ? intl
      : orig;
  return { main, original: keepOrig ? orig : "", intl: keepIntl ? intl : "" };
}

export function buildDiskPreview({
  config,
  ext,
  id3Version,
  intlFormat = "{original} ({international})",
  sampleId,
  backendExample,
}: {
  config: Pick<DestinationConfig, "intl_titles" | "artist_mode" | "artist_separator" | "template">;
  ext: string;
  id3Version?: EncoderProfile["id3_version"];
  intlFormat?: string;
  sampleId: SampleId;
  backendExample?: { tags: Record<string, string[]>; path: string | null } | null;
}): DiskPreviewResult {
  const sample = PREVIEW_SAMPLES[sampleId];
  const fileExt = ext === "flac_lite" ? "flac" : ext;
  const legacy = id3Version === "2.3";
  const intlMode: IntlTitleMode = config.intl_titles ?? "compose";
  const artistMode = config.artist_mode ?? "credit_list";
  const effectiveArtistMode = legacy && artistMode === "primary_list" ? "credit_list" : artistMode;
  const separator = config.artist_separator ?? "";

  const tags: DiskTagRow[] = [];
  const push = (key: string, values: string[], kind: DiskTagRow["kind"]) => {
    if (!values.length) return;
    tags.push({ key, frame: frameForTag(key, fileExt, id3Version), values, kind });
  };

  // For the default bilingual sample, honor the exact tags & path computed by the backend when available
  // so the preview stays 100% consistent with server template rendering, then layer artist_mode on top.
  if (sampleId === "default" && backendExample) {
    const entries = Object.entries(backendExample.tags);
    const artistValues = backendExample.tags.ARTIST ?? [sample.orig.artist];
    for (const [key, values] of entries) {
      if (key === "ARTIST") {
        push("ARTIST", values, "primary");
        if (effectiveArtistMode === "credit_list") {
          if (!legacy) push("ARTISTS", values, "normal");
          else if (separator) push("ARTISTS", [values.join(separator)], "normal");
        }
        continue;
      }
      const kind: DiskTagRow["kind"] =
        key === "ALBUM" || key === "TITLE"
          ? "primary"
          : key.endsWith("_ORIGINAL") || key.endsWith("_INTL")
            ? "orig"
            : "normal";
      push(key, values, kind);
    }
    if (!entries.some(([k]) => k === "ARTIST")) {
      push("ARTIST", artistValues, "primary");
    }
    const warnings: DiskPreviewWarning[] = [];
    if (intlMode === "off") warnings.push("intl_off");
    if (legacy && effectiveArtistMode === "credit_list" && !separator) warnings.push("id3_separator_missing");
    return {
      tags,
      path: backendExample.path ?? "",
      warnings,
      monolingual: false,
    };
  }

  const art = projectField(sample.orig.artist, sample.intl.artist, intlMode, intlFormat);
  const alb = projectField(sample.orig.album, sample.intl.album, intlMode, intlFormat);
  const tit = projectField(sample.orig.title, sample.intl.title, intlMode, intlFormat);

  const listSource =
    intlMode.startsWith("intl") && sample.intl.artists.length
      ? sample.intl.artists
      : intlMode.startsWith("compose") && sample.intl.artists.length
        ? sample.orig.artists.map((o, i) =>
            sample.intl.artists[i] && sample.intl.artists[i] !== o
              ? intlFormat.replace("{original}", o).replace("{international}", sample.intl.artists[i]!)
              : o,
          )
        : sample.orig.artists;

  if (effectiveArtistMode === "primary_list" && !legacy) {
    push("ARTIST", listSource, "primary");
  } else {
    push("ARTIST", [art.main], "primary");
    if (effectiveArtistMode === "credit_list") {
      if (legacy) {
        if (separator) push("ARTISTS", [listSource.join(separator)], "normal");
      } else {
        push("ARTISTS", listSource, "normal");
      }
    }
  }
  if (art.original) push("ARTIST_ORIGINAL", [art.original], "orig");
  if (art.intl) push("ARTIST_INTL", [art.intl], "orig");

  push("ALBUM", [alb.main], "primary");
  if (alb.original) push("ALBUM_ORIGINAL", [alb.original], "orig");
  if (alb.intl) push("ALBUM_INTL", [alb.intl], "orig");

  push("TITLE", [tit.main], "primary");
  if (tit.original) push("TITLE_ORIGINAL", [tit.original], "orig");
  if (tit.intl) push("TITLE_INTL", [tit.intl], "orig");

  const path =
    (config.template || "{artist}/{album}/{track:02}. {title}")
      .replaceAll("{artist}", art.main)
      .replaceAll("{albumartist}", art.main)
      .replaceAll("{album}", alb.main)
      .replaceAll("{year}", sample.orig.year)
      .replaceAll("{date}", sample.orig.year)
      .replaceAll("{track:02}", sample.orig.track)
      .replaceAll("{track}", sample.orig.track)
      .replaceAll("{title}", tit.main) +
    "." +
    fileExt;

  const warnings: DiskPreviewWarning[] = [];
  if (sample.intl.title && intlMode === "off") warnings.push("intl_off");
  if (legacy && effectiveArtistMode === "credit_list" && !separator) warnings.push("id3_separator_missing");

  return { tags, path, warnings, monolingual: !sample.intl.title };
}
