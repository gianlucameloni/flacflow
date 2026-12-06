import type { AlbumSummary } from "../api/types";
import { AlertTriangle } from "lucide-react";
import { Badge } from "./ui/Badge";

/** Badge with the number of check_* warnings (provider + Common pipelines) for an album. */
export function CheckBadge({ album }: { album: AlbumSummary }) {
  if (album.check_count === 0) return null;
  const lines = album.check_warnings
    .filter((c) => c.severity !== "info")
    .map((c) => `${c.message}${c.count > 1 ? ` (×${c.count})` : ""}`);
  return (
    <Badge tone="warn" title={lines.join("\n")}>
      <AlertTriangle size={12} aria-hidden />
      {album.check_count} {album.check_count === 1 ? "avviso" : "avvisi"}
    </Badge>
  );
}
