import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, GitCompare, Play } from "lucide-react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { albumStatus } from "./statusModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

interface Props {
  onRun: () => void;
  title: string;
  slot?: HTMLElement | null;
  runDisabled?: boolean;
  /** Present even for a selection with zero eligible tracks. Export stays workspace-wide. */
  selectedTracks?: number;
  compareOnly?: boolean;
  reviewing?: boolean;
}

/** Workspace actions rendered next to the view switcher. Only rules can target selected tracks. */
export function WorkflowButtons({ onRun, title, slot, runDisabled, selectedTracks, compareOnly, reviewing }: Props) {
  const t = useT();
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const all = albums.data ?? [];
  const list = all.filter((a) => !a.version_status);
  const pending = list.filter((a) => a.pipeline_pending);
  // «ready» is what the album pill says: rules applied, nothing blocking, nothing to decide. The global «Go to export»
  // opens the Export page with only those selected; the others are left out (`?exclude=`)
  const notReady = list.filter((a) => albumStatus(a).level !== "ready");
  const ready = list.length - notReady.length;
  const stage = pending.length > 0 ? "rules" : "export";
  const exportLabel = notReady.length > 0 && ready > 0
    ? t("workspace.exportReadyN", { n: ready })
    : ready > 0 ? t("workspace.goToExportReady", { n: ready }) : t("workspace.goToExport");
  const selection = selectedTracks !== undefined;
  const tip = !selection && pending.length > 0 ? `${title} — ${t("workspace.pendingHint", { n: pending.length })}` : title;
  const buttons = (
    <div className="flex flex-wrap items-center gap-2" data-testid="flow-buttons">
      <Button
        variant={!reviewing && stage === "rules" && !selection ? "primary" : "secondary"}
        icon={compareOnly ? GitCompare : Play}
        data-testid="run-pipeline" onClick={onRun} title={tip} disabled={runDisabled}
      >
        {compareOnly ? t("versions.compare") : t("common.runRules2")}
        {selection ? (
          <Badge data-testid="pipeline-selection">{t("count.track", { n: selectedTracks })}</Badge>
        ) : pending.length > 0 ? (
          <Badge tone="warn" data-testid="pipeline-pending">{t("workspace.pendingBadgeAlbums", { n: pending.length })}</Badge>
        ) : null}
      </Button>
      <Link
        to="/export"
        search={notReady.length > 0 ? { exclude: notReady.map((a) => a.id).join(",") } : {}}
        className={`btn ${stage === "export" && ready && !reviewing ? "btn-primary" : ""}`}
        data-testid="go-export"
        title={t("workspaceReview.exportScope") + " · " + t("workspace.nextStepWrite")}
      >
        {exportLabel} <ArrowRight size={16} aria-hidden />
      </Link>
    </div>
  );
  if (slot === null) return null; // the slot is not mounted yet
  return slot ? createPortal(buttons, slot) : buttons;
}
