import { Copy, FolderCheck } from "lucide-react";
import type { AlbumSummary, DestAlbumCheck } from "../api/types";
import { Badge } from "./ui/Badge";
import { useT, type TFn } from "../i18n";

const FILES_SHOWN = 6;

function presentTitle(t: TFn, p: DestAlbumCheck["present"][number]): string {
  const more = p.total > p.files.length ? ` … (+${p.total - p.files.length})` : "";
  return t("workspace.presentTitle", { folder: p.folder, n: p.total, files: p.files.slice(0, FILES_SHOWN).join(", ") + more });
}

/** Badges of the destination check (DESIGN 14.3): non-blocking warnings about what is already out there. */
export function DestCheckBadges({ check }: { check: DestAlbumCheck | null | undefined }) {
  const t = useT();
  if (!check) return null;
  return (
    <>
      {check.present.map((p) => (
        <Badge key={`${p.destination}:${p.folder}`} tone="warn" title={presentTitle(t, p)} data-testid="album-present">
          <FolderCheck size={12} aria-hidden />
          {t("workspace.alreadyPresentIn", { label: t.msg(p.label) })}
        </Badge>
      ))}
      {check.duplicates.map((d) => (
        <Badge
          key={`${d.destination}:${d.paths.join("|")}`}
          tone="warn"
          title={t("workspace.duplicateTitle", { n: d.tracks, paths: d.paths.join("; ") }) + (d.truncated ? ` ${t("workspace.partialSearch", { search: d.search })}` : "") + ` ${t("workspace.warningOnlyExportAnyway")}`}
          data-testid="album-duplicate"
        >
          <Copy size={12} aria-hidden />
          {t("workspace.likelyDuplicate")}
        </Badge>
      ))}
    </>
  );
}

/** Edits of the overlay not yet exported, and the destination check badges. */
export function AlbumBadges({ album: a, dest = true }: { album: AlbumSummary; dest?: boolean }) {
  const t = useT();
  return (
    <>
      {a.modified_tracks > 0 && (
        <Badge tone="accent" title={a.unexported_changes > 0 ? t("workspace.changesNotExported") : t("workspace.changesAlreadyIn")}>
          {t("workspace.modifiedFN", { n: a.modified_tracks })}
        </Badge>
      )}
      {dest && <DestCheckBadges check={a.dest_check} />}
    </>
  );
}
