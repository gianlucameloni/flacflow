import { usePersistentState } from "../hooks/usePersistentState";
import type { LibraryQuery } from "../api/types";
export { toLibraryPlayItem as libraryPlayTrack } from "./Player";

export const playbackFormats = ["FLAC", "ALAC", "Vorbis", "Opus", "AAC", "MP3"] as const; // i18n-ignore

export function useLibraryFormat() {
  // Honor the combined grouping/format control from earlier versions until the device has its own choice.
  const [legacy] = usePersistentState<{ preferred?: string }>("flacflow.library.browse", {});
  const [stored, save] = usePersistentState("flacflow.library.playbackFormat", legacy?.preferred ?? "");
  const format = playbackFormats.find(codec => codec === stored) ?? "";
  return { format, preferred: format || "FLAC", save };
}

export function libraryParams(query: LibraryQuery): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, item);
    } else if (value || (key === "preferred_format" && value === "")) {
      params.set(key, String(value));
    }
  }
  return params;
}
