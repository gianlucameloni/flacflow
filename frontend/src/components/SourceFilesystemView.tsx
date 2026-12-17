import { useQuery } from "@tanstack/react-query";
import { Archive, ArrowUp, ChevronRight, FileText, Folder } from "lucide-react";
import { useEffect, useRef } from "react";
import { api } from "../api/client";
import type { BrowseEntry, SourceStandaloneItem } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import { countSelectedInside, folderSelectionState } from "./sourceCatalogModel";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Spinner } from "./ui/Spinner";

function FsCheckbox({
  checked,
  indeterminate,
  disabled,
  label,
  onChange,
}: {
  checked: boolean;
  indeterminate: boolean;
  disabled?: boolean;
  label: string;
  onChange: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = indeterminate;
  }, [indeterminate]);
  return (
    <input
      ref={ref}
      type="checkbox"
      checked={checked}
      disabled={disabled}
      aria-label={label}
      onChange={onChange}
      onClick={(e) => e.stopPropagation()}
      className="h-4 w-4 shrink-0 rounded border-zinc-300 text-indigo-600 focus:ring-indigo-500 disabled:opacity-40 dark:border-zinc-600"
    />
  );
}

function toStandalone(entry: BrowseEntry, standalone: SourceStandaloneItem[]): SourceStandaloneItem {
  const known = standalone.find((item) => item.path === entry.path);
  if (known) return known;
  const parentRel = entry.path.includes("/") ? entry.path.slice(0, entry.path.lastIndexOf("/")) : "";
  return {
    kind: entry.kind === "cue" ? "cue" : "zip",
    path: entry.path,
    name: entry.name,
    parent_rel: parentRel,
    size: entry.size ?? 0,
    mtime_ns: 0,
    modified_at: null,
    track_count: entry.flac_count,
    capped: entry.capped,
    artist: "",
    album: entry.name.replace(/\.(zip|cue)$/i, ""),
    year: null,
    error: entry.error ?? null,
    state: "inbox",
  };
}

export interface SourceFilesystemViewProps {
  path: string;
  onPathChange: (path: string) => void;
  selectedFolders: string[];
  standalone: SourceStandaloneItem[];
  selectedStandalone: SourceStandaloneItem | null;
  onToggleFolder: (path: string) => void;
  onSelectStandalone: (item: SourceStandaloneItem) => void;
  onQuickOpen: (path: string) => void;
  busy: boolean;
}

export function SourceFilesystemView({
  path,
  onPathChange,
  selectedFolders,
  standalone,
  selectedStandalone,
  onToggleFolder,
  onSelectStandalone,
  onQuickOpen,
  busy,
}: SourceFilesystemViewProps) {
  const t = useT();
  const browse = useQuery({ queryKey: ["browse", path], queryFn: () => api.browse(path) });
  const data = browse.data;
  const crumbs = path ? path.split("/") : [];

  const audioCount = (n: number, capped: boolean) =>
    capped ? `${n}+ ${t("workspace.audioFilesCapped")}` : t("tools.audioFilesN", { n });

  const foldersLocked = selectedStandalone !== null;
  const standaloneLocked = selectedFolders.length > 0;

  const currentSel = folderSelectionState(path, selectedFolders);
  const currentChecked = currentSel === "selected" || currentSel === "covered";
  const currentCanSelect =
    !foldersLocked &&
    currentSel !== "covered" &&
    !!data &&
    (data.direct_flac_count > 0 || data.entries.some((e) => e.kind === "folder" && e.flac_count > 0));

  return (
    <div className="card overflow-hidden" data-testid="browse-source">
      {/* Breadcrumb + select current folder toggle */}
      <div className="flex flex-wrap items-center gap-1 border-b border-zinc-200 px-3.5 py-2 text-sm dark:border-zinc-800">
        <button
          type="button"
          className="rounded px-1.5 py-0.5 font-medium hover:bg-zinc-100 dark:hover:bg-zinc-800"
          onClick={() => onPathChange("")}
        >
          {t("common.source")}
        </button>
        {crumbs.map((c, i) => (
          <span key={i} className="flex items-center gap-1">
            <span className="text-zinc-500 dark:text-zinc-400">/</span>
            <button
              type="button"
              className="rounded px-1.5 py-0.5 hover:bg-zinc-100 dark:hover:bg-zinc-800"
              onClick={() => onPathChange(crumbs.slice(0, i + 1).join("/"))}
            >
              {c}
            </button>
          </span>
        ))}
        {data && (path !== "" || data.direct_flac_count > 0) && (
          <label
            className={`ml-auto flex items-center gap-2 text-xs font-medium ${
              currentCanSelect ? "cursor-pointer text-zinc-700 dark:text-zinc-300" : "text-zinc-400 dark:text-zinc-500"
            }`}
            title={
              foldersLocked
                ? t("picker.foldersExclusiveHint")
                : currentSel === "covered"
                  ? t("picker.coveredByParent")
                  : undefined
            }
          >
            <FsCheckbox
              checked={currentChecked}
              indeterminate={currentSel === "indeterminate"}
              disabled={!currentCanSelect}
              label={t("picker.selectCurrentFolder")}
              onChange={() => onToggleFolder(path)}
            />
            <span>{t("picker.selectCurrentFolder")}</span>
          </label>
        )}
      </div>

      {browse.isLoading && (
        <p className="flex items-center gap-2 p-4 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> {t("common.loading")}
        </p>
      )}
      {browse.error && (
        <Alert tone="error" className="m-4">
          {browse.error.message}
        </Alert>
      )}

      {data && (
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {path !== "" && (
            <li>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                onClick={() => onPathChange(data.parent ?? "")}
              >
                <ArrowUp size={14} aria-hidden /> {t("common.upOneLevel")}
              </button>
            </li>
          )}

          {data.direct_flac_count > 0 && (
            <li className="px-4 py-2 text-xs text-zinc-500 dark:text-zinc-400">
              {t("workspace.folderDirectFlac", { n: data.direct_flac_count })}
            </li>
          )}

          {data.entries.length === 0 && (
            <li className="px-4 py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">{t("common.noSubfolders")}</li>
          )}

          {data.entries.map((e) => {
            if (e.kind === "cue" || e.kind === "zip") {
              const selected = selectedStandalone?.path === e.path;
              const unreadable = Boolean(e.error) || (e.kind === "zip" && e.flac_count === 0);
              const disabled = standaloneLocked || unreadable;
              const item = toStandalone(e, standalone);
              return (
                <li
                  key={e.path}
                  data-testid={e.kind === "cue" ? "cue-entry" : "zip-entry"}
                  title={standaloneLocked ? t("picker.standaloneExclusiveHint") : undefined}
                  onClick={() => {
                    if (!disabled) onSelectStandalone(item);
                  }}
                  onDoubleClick={() => {
                    if (!disabled && !busy) onQuickOpen(e.path);
                  }}
                  className={`flex items-center gap-3 px-4 py-2 text-sm transition-colors ${
                    selected
                      ? "bg-indigo-50/80 dark:bg-indigo-950/35"
                      : disabled
                        ? "opacity-55"
                        : "cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                  }`}
                >
                  <input
                    type="radio"
                    name="fs-standalone-picker"
                    checked={selected}
                    disabled={disabled}
                    aria-label={t("picker.selectStandalone", { name: e.name })}
                    onChange={() => {
                      if (!disabled) onSelectStandalone(item);
                    }}
                    onClick={(event) => {
                      event.stopPropagation();
                      if (selected) onSelectStandalone(item);
                    }}
                    className="h-4 w-4 shrink-0 border-zinc-300 text-indigo-600 focus:ring-indigo-500 disabled:opacity-40 dark:border-zinc-600"
                  />
                  {e.kind === "zip" ? (
                    <Archive size={16} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />
                  ) : (
                    <FileText size={16} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />
                  )}
                  <span className="min-w-0 break-all font-medium">{e.name}</span>
                  <Badge tone="info">{e.kind === "zip" ? t("common.zip") : t("cue.label")}</Badge>
                  {e.error ? (
                    <Badge tone="error" title={t.msg(e.error)}>
                      {t("workspace.notReadable")}
                    </Badge>
                  ) : e.kind === "zip" ? (
                    <span className="ml-auto text-xs text-zinc-500 dark:text-zinc-400">
                      {e.flac_count}
                      {e.capped ? "+" : ""} FLAC · {fmtSize(e.size ?? 0)}
                    </span>
                  ) : (
                    <span className="ml-auto text-xs text-zinc-500 dark:text-zinc-400">
                      {t("picker.standaloneShort")}
                    </span>
                  )}
                </li>
              );
            }

            const selState = folderSelectionState(e.path, selectedFolders);
            const checked = selState === "selected" || selState === "covered";
            const covered = selState === "covered";
            const indeterminate = selState === "indeterminate";
            const nestedCount = indeterminate ? countSelectedInside(e.path, selectedFolders) : 0;
            const checkDisabled = foldersLocked || covered || e.flac_count === 0;

            return (
              <li
                key={e.path}
                data-testid="fs-folder-entry"
                className={`flex items-center gap-3 px-4 py-1.5 transition-colors ${
                  checked ? "bg-indigo-50/80 dark:bg-indigo-950/35" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                }`}
              >
                <div
                  title={
                    foldersLocked
                      ? t("picker.foldersExclusiveHint")
                      : covered
                        ? t("picker.coveredByParent")
                        : undefined
                  }
                >
                  <FsCheckbox
                    checked={checked}
                    indeterminate={indeterminate}
                    disabled={checkDisabled}
                    label={t("picker.selectFolder", { name: e.name })}
                    onChange={() => onToggleFolder(e.path)}
                  />
                </div>
                <button
                  type="button"
                  className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left text-sm"
                  onClick={() => onPathChange(e.path)}
                >
                  <Folder size={16} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />
                  <span className="truncate font-medium">{e.name}</span>
                  {nestedCount > 0 && (
                    <Badge tone="accent">{t("picker.selectedInsideN", { n: nestedCount })}</Badge>
                  )}
                  <span className="ml-auto shrink-0 text-xs text-zinc-500 dark:text-zinc-400">
                    {audioCount(e.flac_count, e.capped)}
                  </span>
                  <ChevronRight size={14} aria-hidden className="shrink-0 text-zinc-400" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
