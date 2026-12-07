import { Copy, FolderCheck } from "lucide-react";
import type { AlbumSummary, DestAlbumCheck } from "../api/types";
import { plural } from "../lib";
import { Badge } from "./ui/Badge";

const FILES_SHOWN = 6;

function presentTitle(p: DestAlbumCheck["present"][number]): string {
  const more = p.total > p.files.length ? ` … (+${p.total - p.files.length})` : "";
  return `${p.folder} contiene già ${plural(p.total, "file", "file")}: ${p.files.slice(0, FILES_SHOWN).join(", ")}${more}. È solo un avviso: all'export scegli se saltare o sovrascrivere.`;
}

/** Badges of the destination check (DESIGN 14.3): non-blocking warnings about what is already out there. */
export function DestCheckBadges({ check }: { check: DestAlbumCheck | null | undefined }) {
  if (!check) return null;
  return (
    <>
      {check.present.map((p) => (
        <Badge key={`${p.destination}:${p.folder}`} tone="warn" title={presentTitle(p)} data-testid="album-present">
          <FolderCheck size={12} aria-hidden />
          Già presente in {p.label}
        </Badge>
      ))}
      {check.duplicates.map((d) => (
        <Badge
          key={`${d.destination}:${d.paths.join("|")}`}
          tone="warn"
          title={`${plural(d.tracks, "traccia", "tracce")} con lo stesso audio (MD5) in: ${d.paths.join("; ")}.${d.truncated ? ` Ricerca parziale: letti solo i primi file di ${d.search}.` : ""} È solo un avviso: puoi esportare comunque.`}
          data-testid="album-duplicate"
        >
          <Copy size={12} aria-hidden />
          Probabile doppione
        </Badge>
      ))}
    </>
  );
}

/** Edits of the overlay not yet exported, and the destination check badges. */
export function AlbumBadges({ album: a, dest = true }: { album: AlbumSummary; dest?: boolean }) {
  return (
    <>
      {a.modified_tracks > 0 && (
        <Badge tone="accent" title={a.unexported_changes > 0 ? "Modifiche non ancora esportate" : "Modifiche già nei file esportati"}>
          {a.modified_tracks} {a.modified_tracks === 1 ? "modificata" : "modificate"}
        </Badge>
      )}
      {dest && <DestCheckBadges check={a.dest_check} />}
    </>
  );
}
