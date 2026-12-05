import type { AlbumSummary } from "../api/types";

/** Badge with the number of check_* warnings (provider + Common pipelines) for an album. */
export function CheckBadge({ album }: { album: AlbumSummary }) {
  if (album.check_count === 0) return null;
  const lines = album.check_warnings
    .filter((c) => c.severity !== "info")
    .map((c) => `${c.message}${c.count > 1 ? ` (×${c.count})` : ""}`);
  return (
    <span className="badge" title={lines.join("\n")}>
      {album.check_count} avvisi
    </span>
  );
}
