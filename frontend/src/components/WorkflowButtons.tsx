import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, Play } from "lucide-react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { albumStatus } from "./statusModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

/**
 * The two flow buttons of the Workspace views, at page level (DESIGN 18.11): "Apply rules…" (with the badge of the
 * albums still waiting) and "Go to export →". The primary button follows the workflow: the rules while some album
 * never had them applied, then the export. With `slot` (an element, or null while it mounts) the buttons render into that element (the Workspace page
 * puts them next to its view switcher while the views own the selection that is the scope of "Apply rules…").
 * With `albumId` (the single-album page) "Apply rules…" acts on that album only, so its badge speaks of that album
 * («Not applied»), never of the library; the other albums still waiting go in the tooltip. «Go to export» is the
 * same: no library count, and the Export page opens with that album alone selected (`?only=`).
 */
export function WorkflowButtons({ onRun, title, slot, albumId, exportAction, runDisabled }: { onRun: () => void; title: string; slot?: HTMLElement | null; albumId?: number; exportAction?: ReactNode; runDisabled?: boolean }) {
  const t = useT();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const all = albums.data ?? [];
  const list = all.filter((a) => !a.version_status);
  const versionStatus = all.find((a) => a.id === albumId)?.version_status;
  const pending = list.filter((a) => a.pipeline_pending);
  // «ready» is what the album pill says: rules applied, nothing blocking, nothing to decide. The global «Go to export»
  // opens the Export page with only those selected; the others are left out (`?exclude=`)
  const notReady = list.filter((a) => albumStatus(a).level !== "ready");
  const ready = list.length - notReady.length;
  const stage: "rules" | "export" = (albumId !== undefined ? pending.some((a) => a.id === albumId) : pending.length > 0) ? "rules" : "export";
  // on the album page everything speaks of that album: no count of the library, the export opens with it alone
  const exportLabel =
    albumId !== undefined
      ? t("workspace.goToExport")
      : notReady.length > 0 && ready > 0
        ? t("workspace.exportReadyN", { n: ready })
        : ready > 0
          ? t("workspace.goToExportReady", { n: ready })
          : t("workspace.goToExport");
  const thisPending = albumId !== undefined && pending.some((a) => a.id === albumId);
  const others = pending.length - (thisPending ? 1 : 0);
  const tip =
    albumId !== undefined
      ? [title, thisPending ? t("status.rulesPendingHint") : null, others > 0 ? t("workspace.pendingOthersHint", { n: others }) : null].filter(Boolean).join(" — ")
      : pending.length > 0
        ? `${title} — ${t("workspace.pendingHint", { n: pending.length })}`
        : title;
  const buttons = (
    <div className="flex flex-wrap items-center gap-2" data-testid="flow-buttons">
      <Button variant={stage === "rules" ? "primary" : "secondary"} icon={Play} data-testid="run-pipeline" onClick={onRun} title={tip} disabled={runDisabled || versionStatus === "excluded"}>
        {t("common.runRules2")}
        {albumId !== undefined
          ? thisPending && (
              <Badge tone="warn" data-testid="pipeline-pending">
                {t("workspace.pendingThisAlbum")}
              </Badge>
            )
          : pending.length > 0 && (
              <Badge tone="warn" data-testid="pipeline-pending">
                {t("workspace.pendingBadgeAlbums", { n: pending.length })}
              </Badge>
            )}
      </Button>
      {!versionStatus && (exportAction ?? <Link
        to="/export"
        search={albumId !== undefined ? { only: String(albumId) } : notReady.length > 0 ? { exclude: notReady.map((a) => a.id).join(",") } : {}}
        className={`btn ${stage === "export" ? "btn-primary" : ""}`}
        data-testid="go-export"
        title={albumId !== undefined ? t("workspace.exportThisAlbum") : t("workspace.nextStepWrite")}
      >
        {exportLabel} <ArrowRight size={16} aria-hidden />
      </Link>)}
    </div>
  );
  if (slot === null) return null; // the slot is not mounted yet
  return slot ? createPortal(buttons, slot) : buttons;
}
