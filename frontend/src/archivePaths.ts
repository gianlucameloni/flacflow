import { isWindowsPath } from "./nativePaths";
import type { ArchiveKeepFrom } from "./api/types";

export const KEEP_FROM_ORDER: ArchiveKeepFrom[] = ["source_root", "rule_folder", "artist", "album"];

const segs = (p: string) => p.split("/").filter(Boolean);

/** What the backend keeps of an album folder (relative to the source root) below the destination (core/archive_rules.archived_rel). */
export function keptPath(album: string, ruleSource: string, keepFrom: ArchiveKeepFrom): string {
  const parts = segs(album);
  if (keepFrom === "artist") return parts.slice(-2).join("/");
  const cut = keepFrom === "album" ? Math.max(parts.length - 1, 0) : keepFrom === "rule_folder" ? segs(ruleSource).length : 0;
  const kept = parts.slice(cut);
  return (kept.length > 0 ? kept : parts.slice(-1)).join("/");
}

export function joinPath(destination: string, rel: string): string {
  if (isWindowsPath(destination) && destination.includes("\\")) {
    return destination.replace(/[\\/]+$/, "") + "\\" + rel.replaceAll("/", "\\");
  }
  return `${destination.replace(/\/+$/, "")}/${rel}`;
}

/** Settings hint: the destination ends with the folder the whole path from the source root starts with. */
export function repeatsSegment(destination: string, ruleSource: string): string | null {
  const last = segs(isWindowsPath(destination) ? destination.replaceAll("\\", "/") : destination).slice(-1)[0];
  const first = segs(ruleSource)[0];
  return last && first && last.toLowerCase() === first.toLowerCase() ? last : null;
}
