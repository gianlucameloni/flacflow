import type { AlbumSummary } from "../api/types";
import { AlertTriangle } from "lucide-react";
import { Badge } from "./ui/Badge";
import { tMsg, useT } from "../i18n";

/** Badge with the number of check_* warnings (provider + Common pipelines) for an album. */
export function CheckBadge({ album }: { album: AlbumSummary }) {
  const t = useT();
  if (album.check_count === 0) return null;
  const lines = album.check_warnings
    .filter((c) => c.severity !== "info")
    .map((c) => `${tMsg(c.message)}${c.count > 1 ? ` (×${c.count})` : ""}`);
  return (
    <Badge tone="warn" title={lines.join("\n")}>
      <AlertTriangle size={12} aria-hidden />
      {t("count.warning", { n: album.check_count })}
    </Badge>
  );
}
