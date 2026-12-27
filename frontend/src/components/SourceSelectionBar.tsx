import { Archive, ChevronUp, FileText, FolderOpen, X } from "lucide-react";
import { useState } from "react";
import type { PurchaseState, SourceAlbum, SourceStandaloneItem } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import type { FolderSelection } from "./sourceCatalogModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

export interface SourceSelectionBarProps {
  selection: FolderSelection;
  selectedStandalone: SourceStandaloneItem | null;
  allAlbums: SourceAlbum[];
  onRemoveFolder: (path: string) => void;
  onClear: () => void;
  onOpen: () => void;
  onChangeState: (paths: string[], state: PurchaseState) => void;
  opening: boolean;
  mutatingState: boolean;
}

export function SourceSelectionBar({
  selection,
  selectedStandalone,
  allAlbums,
  onRemoveFolder,
  onClear,
  onOpen,
  onChangeState,
  opening,
  mutatingState,
}: SourceSelectionBarProps) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);

  const selectedFolders = selection.paths;
  const count = selectedStandalone ? 1 : selectedFolders.length;
  if (count === 0) return null;

  // Match catalog albums covered by the selected folders for rich summary stats
  const coveredAlbums = selectedStandalone
    ? []
    : allAlbums.filter((a) => {
        const state = selection.state(a.path);
        return state === "selected" || state === "covered";
      });
  const artistCount = new Set(coveredAlbums.map((a) => a.artist.trim().toLowerCase() || "__unknown__")).size;
  const trackCount = coveredAlbums.reduce((acc, a) => acc + a.track_count, 0);
  const totalSize = coveredAlbums.reduce((acc, a) => acc + a.size, 0);

  const triagePaths = selectedStandalone
    ? selectedStandalone.kind === "zip"
      ? [selectedStandalone.path]
      : []
    : selectedFolders.filter((p) => p !== "");
  const allHeld =
    selectedStandalone !== null
      ? selectedStandalone.state === "deferred" || selectedStandalone.state === "ignored" || selectedStandalone.state === "processed"
      : coveredAlbums.length > 0 && coveredAlbums.every((a) => a.state === "deferred" || a.state === "ignored" || a.state === "processed");

  const albumByPath = new Map(allAlbums.map((a) => [a.path, a]));

  return (
    <div
      className="sticky bottom-[calc(0.75rem+var(--player-h,0px))] z-20 mx-auto max-w-5xl rounded-panel border border-indigo-200 bg-white/95 shadow-lg backdrop-blur dark:border-indigo-900/70 dark:bg-zinc-900/95"
      data-testid="selection-bar"
    >
      {expanded && !selectedStandalone && (
        <div className="max-h-56 overflow-y-auto border-b border-zinc-200 px-4 py-2.5 dark:border-zinc-800">
          <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-zinc-500 dark:text-zinc-400">
            <span>{t("picker.selectedItemsList")}</span>
            <button type="button" className="link text-xs" onClick={() => setExpanded(false)}>
              {t("common.close")}
            </button>
          </div>
          <ul className="space-y-1 text-sm">
            {selectedFolders.map((p) => {
              const alb = albumByPath.get(p);
              const label = alb
                ? alb.artist
                  ? `${alb.artist} — ${alb.album}`
                  : alb.album
                : p || t("common.source");
              return (
                <li key={p} className="flex items-center justify-between gap-2 rounded-chip px-1.5 py-1 hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{label}</div>
                    {alb && <div className="truncate font-mono text-caption text-zinc-400">{p}</div>}
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-icon"
                    aria-label={t("picker.removeSelected", { name: label })}
                    onClick={() => onRemoveFolder(p)}
                  >
                    <X size={14} aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 px-4 py-2.5">
        {selectedStandalone ? (
          <div className="flex min-w-0 flex-1 items-center gap-2 text-sm">
            {selectedStandalone.kind === "zip" ? (
              <Archive size={16} aria-hidden className="shrink-0 text-indigo-600 dark:text-indigo-400" />
            ) : (
              <FileText size={16} aria-hidden className="shrink-0 text-indigo-600 dark:text-indigo-400" />
            )}
            <span className="truncate font-semibold">
              {selectedStandalone.kind === "cue" && selectedStandalone.album
                ? selectedStandalone.album
                : selectedStandalone.name}
            </span>
            <Badge tone="info">{t("picker.standaloneShort")}</Badge>
          </div>
        ) : (
          <button
            type="button"
            className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-0.5 text-left text-sm"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
            data-testid="selection-summary"
          >
            <span className="inline-flex items-center gap-1.5 font-semibold text-zinc-900 dark:text-zinc-100">
              <ChevronUp
                size={15}
                aria-hidden
                className={`transition-transform ${expanded ? "rotate-180" : ""}`}
              />
              {t("picker.selectedCount", { n: selectedFolders.length })}
            </span>
            {coveredAlbums.length > 0 && (
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {t("picker.selectedStats", {
                  artists: artistCount,
                  tracks: trackCount,
                  size: fmtSize(totalSize),
                })}
              </span>
            )}
          </button>
        )}

        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {triagePaths.length > 0 &&
            (allHeld ? (
              <Button
                size="sm"
                variant="secondary"
                disabled={mutatingState || opening}
                onClick={() => onChangeState(triagePaths, "inbox")}
              >
                {t("purchases.restore")}
              </Button>
            ) : (
              <>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={mutatingState || opening}
                  onClick={() => onChangeState(triagePaths, "deferred")}
                >
                  {t("picker.actionDefer")}
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={mutatingState || opening}
                  onClick={() => onChangeState(triagePaths, "ignored")}
                >
                  {t("common.ignore")}
                </Button>
              </>
            ))}

          <Button size="sm" variant="ghost" icon={X} disabled={opening} onClick={onClear} data-testid="selection-clear">
            {t("picker.clearSelection")}
          </Button>

          <Button
            variant="primary"
            icon={FolderOpen}
            disabled={opening}
            onClick={onOpen}
            data-testid="open-selected"
          >
            {selectedStandalone || selectedFolders.length === 1
              ? t("picker.openWorkspace")
              : t("picker.openWorkspaceN", { n: selectedFolders.length })}
          </Button>
        </div>
      </div>
    </div>
  );
}
