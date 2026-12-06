import { Check, Copy, PencilLine } from "lucide-react";
import type { AlbumSummary } from "../api/types";
import { fmtDateTime, fmtDay, plural } from "../lib";
import { Badge } from "./ui/Badge";

/**
 * Export state of an album: «già esportato il …» (ok), and the overlay edits: «N modificate dopo l'export»
 * (warn) only when something changed after the last export; edits made before it are folded into the
 * exported badge; never exported = the plain accent «N modificate».
 */
export function ExportedBadges({ album: a }: { album: AlbumSummary }) {
  const since = a.modified_since_export ?? 0;
  const folded = !!a.exported && a.modified_tracks > 0 && since === 0;
  return (
    <>
      {a.exported && (
        <Badge
          tone="ok"
          title={`Ultimo export: ${fmtDateTime(a.exported.at)} (${a.exported.tracks}/${a.track_count} tracce)${folded ? `. ${plural(a.modified_tracks, "traccia modificata", "tracce modificate")} nell'overlay, tutte prima dell'export.` : ""}`}
          data-testid="album-exported"
        >
          <Check size={12} aria-hidden />
          già esportato il {fmtDay(a.exported.at)}
          {a.exported.tracks < a.track_count && ` (${a.exported.tracks}/${a.track_count})`}
        </Badge>
      )}
      {a.exported && since > 0 && (
        <Badge tone="warn" title="Modifiche ai tag fatte dopo l'ultimo export: il file esportato è diverso dall'overlay attuale">
          <PencilLine size={12} aria-hidden />
          {since} {since === 1 ? "modificata" : "modificate"} dopo l'export
        </Badge>
      )}
      {a.duplicate && (
        <Badge
          tone="warn"
          title={`${plural(a.duplicate.tracks, "traccia", "tracce")} con lo stesso audio già esportate da un'altra sorgente: ${a.duplicate.from
            .map((f) => `«${f.album || f.folder}»${f.at ? ` il ${fmtDay(f.at)}` : ""} (${f.folder})`)
            .join("; ")}. È solo un'informazione: puoi esportare comunque.`}
          data-testid="album-duplicate"
        >
          <Copy size={12} aria-hidden />
          possibile acquisto doppio
        </Badge>
      )}
      {!a.exported && a.modified_tracks > 0 && (
        <Badge tone="accent">
          {a.modified_tracks} {a.modified_tracks === 1 ? "modificata" : "modificate"}
        </Badge>
      )}
    </>
  );
}
