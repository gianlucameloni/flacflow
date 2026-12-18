import {
  Archive,
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Disc3,
  FileText,
  FolderOpen,
  MoreHorizontal,
} from "lucide-react";
import { type MouseEvent, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { PurchaseAuto, PurchaseState, SourceAlbum, SourceStandaloneItem } from "../api/types";
import { labelMap, useT } from "../i18n";
import { fmtSize } from "../lib";
import { type CatalogFilterProps, CatalogFilters } from "./CatalogFilters";
import { type Anchor, MenuItem, Popover, anchorOf } from "./Popover";
import {
  type AlbumGroup,
  type CatalogFormatFilter,
  type CatalogGroupBy,
  type CatalogSortBy,
  type CatalogSortDir,
  type CatalogStatusFilter,
  folderSelectionState,
} from "./sourceCatalogModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";

const AUTO_LABEL = labelMap<PurchaseAuto["status"]>("purchaseAuto");

function AutoNote({ auto }: { auto: PurchaseAuto }) {
  const t = useT();
  const tone = auto.status === "needs_attention" ? "warn" : auto.status === "done" ? "ok" : "info";
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs" data-testid="purchase-auto">
      <Badge tone={tone}>{AUTO_LABEL[auto.status]}</Badge>
      {auto.provider && <span className="text-zinc-500 dark:text-zinc-400">{auto.provider}</span>}
      {auto.reason && <span className="min-w-0 flex-1 text-zinc-700 dark:text-zinc-300">{t.msg(auto.reason)}</span>}
    </div>
  );
}

function TriCheckbox({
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

function formatTone(a: SourceAlbum): "accent" | "ok" | "warn" | "neutral" {
  if (a.source_kind === "mixed") return "warn";
  if (a.source_kind === "lossy") return "neutral";
  if (a.hi_res) return "accent";
  return "ok";
}

function StateBadge({ state }: { state: PurchaseState }) {
  const t = useT();
  if (state === "inbox") return null;
  const tone = state === "attention" ? "warn" : "neutral";
  const key =
    state === "attention" ? "purchases.attention" : state === "deferred" ? "purchases.deferred" : "purchases.ignored";
  return <Badge tone={tone}>{t(key)}</Badge>;
}

function AlbumThumb({ coverRel }: { coverRel: string | null }) {
  const [failed, setFailed] = useState(false);
  if (!coverRel || failed) {
    return (
      <div className="grid size-10 shrink-0 place-items-center rounded bg-zinc-100 text-zinc-400 dark:bg-zinc-800 dark:text-zinc-500">
        <Disc3 size={18} aria-hidden />
      </div>
    );
  }
  return (
    <img
      src={api.sourceCoverUrl(coverRel)}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
      className="size-10 shrink-0 rounded object-cover ring-1 ring-zinc-200 dark:ring-zinc-700"
    />
  );
}

export interface SourceCatalogViewProps extends CatalogFilterProps {
  groups: AlbumGroup[];
  visibleAlbums: SourceAlbum[];
  standalone: SourceStandaloneItem[];
  genres: string[];
  counts: { active: number; attention: number; held: number; total: number };
  statusFilter: CatalogStatusFilter;
  onStatusFilter: (v: CatalogStatusFilter) => void;
  formatFilter: CatalogFormatFilter;
  onFormatFilter: (v: CatalogFormatFilter) => void;
  genreFilter: string;
  onGenreFilter: (v: string) => void;
  groupBy: CatalogGroupBy;
  onGroupBy: (v: CatalogGroupBy) => void;
  sortBy: CatalogSortBy;
  onSortBy: (v: CatalogSortBy) => void;
  sortDir: CatalogSortDir;
  onToggleSortDir: () => void;
  collapsed: Set<string>;
  onToggleCollapse: (groupKey: string) => void;
  selectedFolders: string[];
  selectedStandalone: SourceStandaloneItem | null;
  onToggleAlbum: (path: string, shiftKey: boolean) => void;
  onToggleGroup: (paths: string[]) => void;
  onSelectStandalone: (item: SourceStandaloneItem) => void;
  onQuickOpen: (path: string) => void;
  onInspectInFs: (parentRel: string) => void;
  onChangeState: (paths: string[], state: PurchaseState) => void;
  busy: boolean;
}

export function SourceCatalogView({
  groups,
  visibleAlbums,
  standalone,
  genres,
  options,
  available,
  details,
  onDetails,
  counts,
  statusFilter,
  onStatusFilter,
  formatFilter,
  onFormatFilter,
  genreFilter,
  onGenreFilter,
  groupBy,
  onGroupBy,
  sortBy,
  onSortBy,
  sortDir,
  onToggleSortDir,
  collapsed,
  onToggleCollapse,
  selectedFolders,
  selectedStandalone,
  onToggleAlbum,
  onToggleGroup,
  onSelectStandalone,
  onQuickOpen,
  onInspectInFs,
  onChangeState,
  busy,
}: SourceCatalogViewProps) {
  const t = useT();
  const [menu, setMenu] = useState<{
    anchor: Anchor;
    path: string;
    parentRel: string;
    state: PurchaseState;
    canTriage: boolean;
  } | null>(null);

  const foldersLocked = selectedStandalone !== null;
  const standaloneLocked = selectedFolders.length > 0;

  const statusChips: { value: CatalogStatusFilter; label: string; count?: number }[] = [
    { value: "active", label: t("picker.filterActive"), count: counts.active },
    ...(counts.attention > 0 ? [{ value: "attention" as const, label: t("purchases.attention"), count: counts.attention }] : []),
    ...(counts.held > 0 ? [{ value: "held" as const, label: t("picker.filterHeld"), count: counts.held }] : []),
    { value: "all", label: t("picker.filterAll"), count: counts.total },
  ];

  const formatChips: { value: CatalogFormatFilter; label: string }[] = [
    { value: "all", label: t("picker.formatAll") },
    { value: "lossless", label: t("picker.formatLossless") },
    { value: "hires", label: t("picker.formatHiRes") },
    { value: "lossy", label: t("picker.formatLossy") },
  ];

  const handleAlbumRowClick = (e: MouseEvent, path: string, disabled: boolean) => {
    if (disabled) return;
    onToggleAlbum(path, e.shiftKey);
  };

  const hasContent = visibleAlbums.length > 0 || standalone.length > 0;

  return (
    <div className="space-y-3" data-testid="catalog-view">
      {/* Filters + Group / Sort controls */}
      <div className="card space-y-2.5 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label={t("picker.filterStatusLabel")}>
            {statusChips.map((chip) => {
              const active = statusFilter === chip.value;
              return (
                <button
                  key={chip.value}
                  type="button"
                  aria-pressed={active}
                  data-testid={`status-filter-${chip.value}`}
                  onClick={() => onStatusFilter(chip.value)}
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                    active
                      ? "bg-indigo-600 text-white"
                      : "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                  }`}
                >
                  <span>{chip.label}</span>
                  {chip.count !== undefined && (
                    <span className={active ? "text-indigo-100" : "text-zinc-500 dark:text-zinc-400"}>{chip.count}</span>
                  )}
                </button>
              );
            })}
          </div>

          <span className="hidden h-4 w-px bg-zinc-200 sm:inline-block dark:bg-zinc-700" aria-hidden />

          <div className="flex flex-wrap items-center gap-1" role="group" aria-label={t("picker.filterFormatLabel")}>
            {formatChips.map((chip) => {
              const active = formatFilter === chip.value;
              return (
                <button
                  key={chip.value}
                  type="button"
                  aria-pressed={active}
                  data-testid={`format-filter-${chip.value}`}
                  onClick={() => onFormatFilter(chip.value)}
                  className={`rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                    active
                      ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                      : "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                  }`}
                >
                  {chip.label}
                </button>
              );
            })}
          </div>

        </div>
        <div className="flex flex-wrap items-center gap-2">
          {genres.length > 0 && (
            <select
              className="input h-7 w-auto max-w-48 py-0 text-xs"
              aria-label={t("picker.filterGenreLabel")}
              data-testid="genre-filter"
              value={genreFilter}
              onChange={(e) => onGenreFilter(e.target.value)}
            >
              <option value="">{t("picker.genreAll")}</option>
              {genres.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          )}

          <CatalogFilters options={options} available={available} details={details} onDetails={onDetails} />
          <div className="ml-auto flex w-full flex-nowrap items-center gap-2 whitespace-nowrap sm:w-auto">
            <label className="flex min-w-0 flex-1 items-center gap-1.5 text-xs text-zinc-600 sm:flex-none dark:text-zinc-400">
              <span>{t("picker.groupBy")}</span>
              <select
                className="input h-7 min-w-0 py-0 text-xs sm:w-auto"
                data-testid="catalog-group-by"
                value={groupBy}
                onChange={(e) => onGroupBy(e.target.value as CatalogGroupBy)}
              >
                <option value="artist">{t("picker.groupArtist")}</option>
                <option value="store">{t("picker.groupStore")}</option>
                <option value="none">{t("picker.groupNone")}</option>
              </select>
            </label>

            <label className="flex min-w-0 flex-1 items-center gap-1.5 text-xs text-zinc-600 sm:flex-none dark:text-zinc-400">
              <span>{t("picker.sortBy")}</span>
              <select
                className="input h-7 min-w-0 py-0 text-xs sm:w-auto"
                data-testid="catalog-sort-by"
                value={sortBy}
                onChange={(e) => onSortBy(e.target.value as CatalogSortBy)}
              >
                <option value="artist">{t("picker.sortArtist")}</option>
                <option value="date">{t("picker.sortDate")}</option>
                <option value="modified">{t("picker.sortModified")}</option>
                <option value="album">{t("picker.sortAlbum")}</option>
                <option value="quality">{t("picker.sortQuality")}</option>
                <option value="tracks">{t("picker.sortTracks")}</option>
                <option value="size">{t("picker.sortSize")}</option>
              </select>
            </label>

            <Button
              size="sm"
              variant="secondary"
              data-testid="catalog-sort-dir"
              aria-label={sortDir === "asc" ? t("picker.sortAsc") : t("picker.sortDesc")}
              title={sortDir === "asc" ? t("picker.sortAsc") : t("picker.sortDesc")}
              onClick={onToggleSortDir}
            >
              {sortDir === "asc" ? <ArrowUp size={14} aria-hidden /> : <ArrowDown size={14} aria-hidden />}
            </Button>
          </div>
        </div>
      </div>

      {/* Empty state */}
      {!hasContent && (
        <EmptyState title={counts.total === 0 ? t("picker.emptySourceTitle") : t("picker.noMatchesTitle")}>
          {counts.total === 0 ? t("picker.emptySourceBody") : t("picker.noMatchesBody")}
        </EmptyState>
      )}

      {/* Album groups */}
      {groups.map((group) => {
        const isGrouped = groupBy !== "none";
        const isCollapsed = isGrouped && collapsed.has(group.key);
        const groupPaths = group.albums.map((a) => a.path);
        const states = groupPaths.map((p) => folderSelectionState(p, selectedFolders));
        const allPicked = states.length > 0 && states.every((s) => s === "selected" || s === "covered");
        const somePicked = !allPicked && states.some((s) => s === "selected" || s === "covered" || s === "indeterminate");
        const allCoveredByAncestor = states.length > 0 && states.every((s) => s === "covered");

        return (
          <section
            key={group.key}
            className="card overflow-hidden"
            data-testid={isGrouped ? "catalog-group" : "catalog-flat"}
            data-group-label={group.label}
          >
            {isGrouped && (
              <div className="flex items-center gap-2.5 border-b border-zinc-200 bg-zinc-50/80 px-3.5 py-2 dark:border-zinc-800 dark:bg-zinc-900/50">
                <TriCheckbox
                  checked={allPicked}
                  indeterminate={somePicked}
                  disabled={foldersLocked || allCoveredByAncestor}
                  label={t("picker.selectGroup", { name: group.label })}
                  onChange={() => onToggleGroup(groupPaths)}
                />
                <button
                  type="button"
                  onClick={() => onToggleCollapse(group.key)}
                  aria-expanded={!isCollapsed}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  {isCollapsed ? (
                    <ChevronRight size={16} aria-hidden className="shrink-0 text-zinc-500" />
                  ) : (
                    <ChevronDown size={16} aria-hidden className="shrink-0 text-zinc-500" />
                  )}
                  <span className="truncate text-sm font-semibold text-zinc-900 dark:text-zinc-100">{group.label}</span>
                  <span className="shrink-0 text-xs text-zinc-500 dark:text-zinc-400">
                    {t("count.album", { n: group.albums.length })} · {t("count.track", { n: group.trackCount })} · {fmtSize(group.totalSize)}
                  </span>
                </button>
              </div>
            )}

            {!isCollapsed && (
              <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {group.albums.map((album) => {
                  const selState = folderSelectionState(album.path, selectedFolders);
                  const checked = selState === "selected" || selState === "covered";
                  const covered = selState === "covered";
                  const disabled = foldersLocked || covered;
                  const metaParts = [
                    groupBy !== "artist" ? album.artist || t("workspace.unknownArtist") : null,
                    album.year ? String(album.year) : null,
                    t("count.track", { n: album.track_count }) +
                      (album.disc_count > 1 ? ` · ${t("workspace.discsN", { n: album.disc_count })}` : ""),
                    fmtSize(album.size),
                  ].filter(Boolean);

                  return (
                    <li
                      key={album.path}
                      data-testid="catalog-album"
                      data-album-path={album.path}
                      title={
                        foldersLocked
                          ? t("picker.foldersExclusiveHint")
                          : covered
                            ? t("picker.coveredByParent")
                            : undefined
                      }
                      onClick={(e) => handleAlbumRowClick(e, album.path, disabled)}
                      onDoubleClick={() => {
                        if (!disabled && !busy) onQuickOpen(album.path);
                      }}
                      className={`flex items-start gap-3 px-3.5 py-2.5 transition-colors ${
                        checked
                          ? "bg-indigo-50/80 dark:bg-indigo-950/35"
                          : disabled
                            ? "opacity-55"
                            : "cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/50"
                      }`}
                    >
                      <div className="pt-2.5">
                        <TriCheckbox
                          checked={checked}
                          indeterminate={false}
                          disabled={disabled}
                          label={t("picker.selectAlbum", { name: album.album })}
                          onChange={() => onToggleAlbum(album.path, false)}
                        />
                      </div>

                      <AlbumThumb coverRel={album.cover_rel} />

                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                          <span className="truncate text-sm font-medium text-zinc-900 dark:text-zinc-100">
                            {album.album}
                          </span>
                          {album.format_label && <Badge tone={formatTone(album)}>
                            {album.source_kind === "mixed" ? t("source.mixed") : album.format_label}
                          </Badge>}
                          <StateBadge state={album.state} />
                          {!album.from_tags && (
                            <span className="text-[11px] text-zinc-500 dark:text-zinc-400">
                              {t("picker.fromFolderName")}
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                          <span>{metaParts.join(" · ")}</span>
                          {album.parent_rel && (
                            <span className="truncate font-mono text-[11px] text-zinc-400 dark:text-zinc-500" title={album.path}>
                              {album.parent_rel}
                            </span>
                          )}
                        </div>
                        {album.reason && !album.auto && (
                          <p className="mt-0.5 text-xs text-amber-700 dark:text-amber-400">{t.msg(album.reason)}</p>
                        )}
                        {album.auto && <AutoNote auto={album.auto} />}
                      </div>

                      <div className="shrink-0 pt-1">
                        <button
                          type="button"
                          className="btn btn-ghost btn-icon"
                          aria-label={t("picker.moreActions", { name: album.album })}
                          aria-haspopup="menu"
                          data-testid="catalog-album-menu"
                          onClick={(e) => {
                            e.stopPropagation();
                            setMenu({
                              anchor: anchorOf(e.currentTarget),
                              path: album.path,
                              parentRel: album.parent_rel,
                              state: album.state,
                              canTriage: true,
                            });
                          }}
                        >
                          <MoreHorizontal size={16} aria-hidden />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        );
      })}

      {/* Standalone ZIP & CUE section */}
      {standalone.length > 0 && (
        <section className="card overflow-hidden" data-testid="catalog-standalone">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 bg-zinc-50/80 px-3.5 py-2 dark:border-zinc-800 dark:bg-zinc-900/50">
            <div>
              <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                {t("picker.standaloneSection")}
              </h2>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("picker.standaloneHint")}</p>
            </div>
            <Badge tone="neutral">{standalone.length}</Badge>
          </div>
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {standalone.map((item) => {
              const selected = selectedStandalone?.path === item.path;
              const unreadable = Boolean(item.error) || (item.kind === "zip" && item.track_count === 0);
              const disabled = standaloneLocked || unreadable;
              const title = item.kind === "cue" && item.album ? item.album : item.name;
              const subParts = [
                item.artist || null,
                item.year ? String(item.year) : null,
                item.track_count > 0
                  ? item.kind === "zip"
                    ? `${item.track_count}${item.capped ? "+" : ""} FLAC`
                    : t("count.track", { n: item.track_count })
                  : null,
                item.size > 0 ? fmtSize(item.size) : null,
              ].filter(Boolean);

              return (
                <li
                  key={item.path}
                  data-testid={`standalone-${item.kind}`}
                  data-standalone-path={item.path}
                  title={standaloneLocked ? t("picker.standaloneExclusiveHint") : undefined}
                  onClick={() => {
                    if (!disabled) onSelectStandalone(item);
                  }}
                  onDoubleClick={() => {
                    if (!disabled && !busy) onQuickOpen(item.path);
                  }}
                  className={`flex items-start gap-3 px-3.5 py-2.5 transition-colors ${
                    selected
                      ? "bg-indigo-50/80 dark:bg-indigo-950/35"
                      : disabled
                        ? "opacity-55"
                        : "cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/50"
                  }`}
                >
                  <div className="pt-1">
                    <input
                      type="radio"
                      name="standalone-picker"
                      checked={selected}
                      disabled={disabled}
                      aria-label={t("picker.selectStandalone", { name: title })}
                      onChange={() => {
                        if (!disabled) onSelectStandalone(item);
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (selected) onSelectStandalone(item);
                      }}
                      className="h-4 w-4 shrink-0 border-zinc-300 text-indigo-600 focus:ring-indigo-500 disabled:opacity-40 dark:border-zinc-600"
                    />
                  </div>

                  <div className="pt-0.5 text-zinc-500 dark:text-zinc-400">
                    {item.kind === "zip" ? <Archive size={18} aria-hidden /> : <FileText size={18} aria-hidden />}
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      <span className="truncate text-sm font-medium text-zinc-900 dark:text-zinc-100">{title}</span>
                      <Badge tone="info">{item.kind === "zip" ? t("common.zip") : t("cue.label")}</Badge>
                      {item.error && (
                        <Badge tone="error" title={t.msg(item.error)}>
                          {t("workspace.notReadable")}
                        </Badge>
                      )}
                      <StateBadge state={item.state} />
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                      {subParts.length > 0 && <span>{subParts.join(" · ")}</span>}
                      {item.parent_rel && (
                        <span className="truncate font-mono text-[11px] text-zinc-400 dark:text-zinc-500" title={item.path}>
                          {item.parent_rel}
                        </span>
                      )}
                    </div>
                    {item.auto && <AutoNote auto={item.auto} />}
                  </div>

                  <div className="shrink-0">
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      aria-label={t("picker.moreActions", { name: title })}
                      aria-haspopup="menu"
                      onClick={(e) => {
                        e.stopPropagation();
                        setMenu({
                          anchor: anchorOf(e.currentTarget),
                          path: item.path,
                          parentRel: item.parent_rel,
                          state: item.state,
                          canTriage: item.kind === "zip",
                        });
                      }}
                    >
                      <MoreHorizontal size={16} aria-hidden />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {/* Row overflow menu */}
      {menu && (
        <Popover
          role="menu"
          anchor={menu.anchor}
          onClose={() => setMenu(null)}
          label={t("picker.rowActions")}
          className="w-52 py-1"
        >
          <MenuItem
            onClick={() => {
              const target = menu.parentRel;
              setMenu(null);
              onInspectInFs(target);
            }}
          >
            <FolderOpen size={14} aria-hidden className="inline-block" /> {t("picker.showInFilesystem")}
          </MenuItem>
          {menu.canTriage && menu.state !== "deferred" && (
            <MenuItem
              onClick={() => {
                const p = menu.path;
                setMenu(null);
                onChangeState([p], "deferred");
              }}
            >
              {t("picker.actionDefer")}
            </MenuItem>
          )}
          {menu.canTriage && menu.state !== "ignored" && (
            <MenuItem
              onClick={() => {
                const p = menu.path;
                setMenu(null);
                onChangeState([p], "ignored");
              }}
            >
              {t("common.ignore")}
            </MenuItem>
          )}
          {menu.canTriage && menu.state !== "inbox" && (
            <MenuItem
              onClick={() => {
                const p = menu.path;
                setMenu(null);
                onChangeState([p], "inbox");
              }}
            >
              {t("purchases.restore")}
            </MenuItem>
          )}
        </Popover>
      )}
    </div>
  );
}
