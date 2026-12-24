import type { LibraryAlbumTrack, LibraryQuality, LibraryTrackResult } from "../api/types";
import { getLang } from "../i18n";

export function audioQuality(info?: LibraryQuality) {
  if (!info?.codec) return "";
  const { sample_rate: hz, bitrate, bitrate_mode: mode, depth } = info;
  const rate = hz ? `${(hz / 1000).toLocaleString(getLang())} kHz` : "";
  if (info.codec === "MP3") {
    const encoding = [bitrate ? `${bitrate} kbps` : "", mode].filter(Boolean).join(" ");
    return [encoding, rate].filter(Boolean).join(" · ");
  }
  return [rate, depth].filter(Boolean).join(" / ");
}

export function trackQuality(track: LibraryTrackResult | LibraryAlbumTrack, includeCodec = false) {
  const codec = track.format.split(" ")[0]!;
  const depth = track.format.split("/")[1] ?? null;
  const quality = audioQuality({ codec, depth, sample_rate: track.sample_rate, bitrate: track.bitrate, bitrate_mode: track.bitrate_mode });
  return [includeCodec && codec, quality].filter(Boolean).join(" · ");
}
