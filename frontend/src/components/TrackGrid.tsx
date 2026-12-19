import { ExportHint } from "./ExportHint";
import { useGridExportHints } from "../hooks/useGridExportHints";
import { projectedOriginal, type OriginalColumns } from "../grid/originals";
import {
  type ColumnDef,
  type ColumnSizingInfoState,
  type ColumnSizingState,
  type Row,
  type SortingState,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  type ClipboardEvent,
  type KeyboardEvent,
  type MouseEvent,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlbumStatus } from "./AlbumStatus";
import { Cover } from "./Cover";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { TrackPlayButton } from "./Player";
import { AlertTriangle, ArrowDown, ArrowUp, AudioLines, ChevronDown, ChevronRight, Image as ImageIcon, Pencil } from "lucide-react";
import { api } from "../api/client";
import type { EditItem, TagOp, TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { AnalysisCell } from "./AnalysisBadge";
import { IntegrityCell, integrityTitle } from "./IntegrityBadge";
import { IntegrityIcon, VerdictIcon } from "./StatusIcons";
import { VERDICT_LABEL, isSuspectVerdict } from "../lib";
import {
  FIXED_LABELS,
  FIXED_TAGS,
  REQUIRED_TAGS,
  isRequiredTag,
  formatValues,
  isTextEntry,
  lookup,
  naturalCompare,
  needsListEditor,
  parseValues,
  toTsv,
  unionKeys,
} from "../grid/tags";
import {
  coverOnlyMsg,
  type ClipCell,
  noCoverInTagMsg,
  cellsFromText,
  coverText,
  getClipboardPayload,
  setClipboardPayload,
} from "../grid/clipboard";
import { MultiValueEditor } from "./MultiValueEditor";
import { type Anchor, MenuHeading, MenuItem, MenuSep, Popover, anchorOf } from "./Popover";
import { toastUndoable } from "../hooks/useHistory";
import { toast } from "./Toast";
import { EmptyState } from "./ui/EmptyState";
import { tMsg, useT, type Msg } from "../i18n";

/**
 * Shared, virtualized, editable track grid (album view and all-tracks view).
 *
 * Selection is controlled by the page. Edits go through `TrackActions` (backend changesets);
 * dialogs (set value, find/replace, ...) are opened through `onColumnAction` / `onRowAction`.
 */

export interface GridLayout {
  /** saved column order (ids); unknown/new columns are appended in default order */
  order: string[];
  hidden: string[];
  /** custom tag columns added with "+ Colonna" (shown even when no track has the tag) */
  custom: string[];
  /** default-hidden columns the user turned on */
  shown?: string[];
  /** column widths in px set by the user (resize handle); columns without an entry use their default width */
  widths?: Record<string, number>;
  /** Grouped views created with the Title-first default also keep it after width-only changes. */
  pathAfterTitle?: true;
}
export const EMPTY_LAYOUT: GridLayout = { order: [], hidden: [], custom: [], pathAfterTitle: true };

/** Columns that start hidden (available in the column chooser): the check results, which only matter when a track
 * is not OK (the File cell shows an icon then). The user opts in from the Columns menu (layout.shown). */
export const DEFAULT_HIDDEN = new Set(["_integrity", "_analysis"]);
/** Tag columns that are hidden by default while there is nothing to tell: the disc ones of a single-disc album. */
export const DISC_COLUMNS = new Set(["tag:DISCNUMBER", "tag:DISCTOTAL"]);
/** True when the tracks span more than one disc of some album. */
export function isMultiDisc(tracks: readonly TrackRow[]): boolean {
  const discs = new Map<number, Set<number>>();
  for (const t of tracks) {
    const set = discs.get(t.album_id) ?? new Set<number>();
    set.add(t.disc ?? 1);
    discs.set(t.album_id, set);
  }
  return [...discs.values()].some((s) => s.size > 1);
}
/** A column is hidden when the user hid it, or by default (check columns; DISC on a single disc) unless the user
 * turned it on (`shown`). Layouts saved before these defaults keep what they customised: only `hidden` and `shown`
 * entries count, everything else follows the new defaults. */
export const isColumnHidden = (l: GridLayout, id: string, multidisc = true): boolean =>
  l.hidden.includes(id) || ((DEFAULT_HIDDEN.has(id) || (!multidisc && DISC_COLUMNS.has(id))) && !(l.shown ?? []).includes(id));
export function withHidden(l: GridLayout, id: string, hidden: boolean): GridLayout {
  const shown = (l.shown ?? []).filter((s) => s !== id);
  return {
    ...l,
    hidden: hidden ? [...new Set([...l.hidden, id])] : l.hidden.filter((h) => h !== id),
    shown: hidden ? shown : [...shown, id],
  };
}

export type ColumnAction = "set_value" | "find_replace" | "case" | "rename_tag";
export type RowAction = "move";

export type GridMode = "album" | "all";

export interface TrackGridProps {
  originals: OriginalColumns;
  tracks: TrackRow[];
  /** Includes fields present only on rows hidden by filters. */
  knownKeys?: string[];
  mode: GridMode;
  groupByAlbum?: boolean;
  /** with grouping on: render album header rows (default) or only the ordered track rows */
  showAlbumHeaders?: boolean;
  selection: ReadonlySet<number>;
  onSelectionChange: (next: Set<number>, explicit?: boolean) => void;
  /** Lets the workbench dismiss an overlapping drawer before the editor takes focus. */
  onEditStart: () => void;
  actions: TrackActions;
  layout: GridLayout;
  onLayoutChange: (next: GridLayout) => void;
  onColumnAction: (action: ColumnAction, tagKey: string) => void;
  onRowAction: (action: RowAction) => void;
  /** opens the spectrogram of a track (context menu) */
  onSpectrogram?: (trackId: number) => void;
  /** plays a track in the global player (play button of the identity cell) */
  onPlay?: (trackId: number) => void;
  /** reports the ids in displayed order (sorted/filtered/grouped): bulk operations use it */
  onOrder?: (ids: number[]) => void;
}

interface ColMeta {
  preview?: OriginalColumns[number];
  kind: "original" | "tag" | "file" | "album" | "path" | "cover" | "integrity" | "analysis";
  tagKey?: string;
  label: string;
}

/** Header texts shorter than the full name (the full name stays in the tooltip). */
const STICKY_BG = "bg-white dark:bg-zinc-900";
// i18n-ignore (CSS classes)
const STICKY_EDGE = "border-r border-zinc-200 shadow-[3px_0_4px_-3px_rgba(0,0,0,0.25)] dark:border-zinc-700";
/** Opaque background of a pinned cell: it must hide what scrolls underneath, in every row state. */
const stickyBg = (selected: boolean) =>
  selected ? "bg-(--surface-selected)" : `${STICKY_BG} group-hover:bg-zinc-50 dark:group-hover:bg-zinc-800`;

// i18n-ignore (CSS)
const MODIFIED_BAR = "inset 3px 0 0 0 var(--modified)";
// i18n-ignore (CSS)
const MODIFIED_BAR_STICKY = `${MODIFIED_BAR}, 3px 0 4px -3px rgba(0,0,0,0.25)`;
const ROW_H = 32;
const GROUP_H = 34;
const HEADER_H = 36;
const CHECK_W = 36;

export const tagColId = (key: string) => `tag:${key.toUpperCase()}`;

/** Narrowest / widest default width of a column, and the narrowest width a drag can reach. */
const COL_MIN = 80;
const COL_MAX = 360;
const COL_DRAG_MIN = 40;
const COL_DRAG_MAX = 900;
/** double-click autofit never goes beyond this */
const COL_FIT_MAX = 480;
/** header chrome besides the label: cell padding, gap, column-menu button, the sort arrow and the pencil of editable columns */
const HEADER_CHROME = 72;
/** cell chrome besides the text: horizontal padding and a little air */
const CELL_CHROME = 24;
// i18n-ignore (CSS font stack)
const MONO_FONT = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";

let measureCtx: CanvasRenderingContext2D | null | undefined;
/** Width of `text` in px in the given CSS font (canvas measurement; rough estimate without canvas). */
function textWidth(text: string, font: string): number {
  if (measureCtx === undefined) {
    try {
      measureCtx = document.createElement("canvas").getContext("2d");
    } catch {
      measureCtx = null;
    }
  }
  if (!measureCtx) return text.length * 7;
  measureCtx.font = font;
  return measureCtx.measureText(text).width;
}
const bodyFamily = () => (typeof document === "undefined" ? "sans-serif" : getComputedStyle(document.body).fontFamily || "sans-serif");

/** Width the header label needs (uppercase, 12px medium, tracking-wide) plus its icons. */
function headerWidth(label: string): number {
  const text = label.toUpperCase();
  return Math.ceil(textWidth(text, `500 12px ${bodyFamily()}`) + text.length * 0.3) + HEADER_CHROME;
}

/** Preferred widths of well-known tags; they are never narrower than their header needs. */
function widthFor(key: string): number {
  const k = key.toUpperCase();
  if (k === "TITLE") return 260;
  if (k === "ARTIST" || k === "ALBUMARTIST" || k === "ALBUM") return 190;
  if (k === "DISCNUMBER") return 64;
  if (k === "TRACKNUMBER") return 56;
  if (k === "COMMENT") return 220;
  return 0;
}

/** Default width of a tag column: what its header needs, within COL_MIN..COL_MAX (other tags: at least 110). */
function tagWidth(key: string, headerLabel: string, hintWidth: number): number {
  const special = widthFor(key);
  return Math.min(COL_MAX, Math.max(special || 110, special ? 0 : COL_MIN, headerWidth(headerLabel) + hintWidth));
}

/** Column ids available for the data, in default order. */
export function defaultColumnIds(
  mode: GridMode,
  keys: string[],
  layout: Pick<GridLayout, "custom" | "pathAfterTitle">,
  { grouped, headers }: { grouped?: boolean; headers?: boolean },
  originals: OriginalColumns = [],
): { id: string; key?: string }[] {
  const out: { id: string; key?: string }[] = [{ id: "_cover" }];
  const pathAfterTitle = mode === "all" && grouped && layout.pathAfterTitle;
  // When the group header names the album, show the file in each row.
  out.push({ id: mode === "all" && !(grouped && headers) ? "_album" : "_file" });
  if (mode === "all" && !pathAfterTitle) out.push({ id: "_path" });
  out.push({ id: "_integrity" }, { id: "_analysis" });
  const seen = new Set<string>();
  const add = (k: string) => {
    const f = k.toUpperCase();
    if (seen.has(f)) return;
    seen.add(f);
    out.push({ id: tagColId(k), key: k });
  };
  for (const k of FIXED_TAGS) {
    add(k);
    if (k === "TITLE" && pathAfterTitle) out.push({ id: "_path" });
  }
  for (const k of REQUIRED_TAGS) add(k);
  for (const k of keys) add(k);
  for (const k of layout.custom) add(k);
  out.push(...originals);
  return out;
}

export function orderedColumnIds(layout: GridLayout, available: string[]): string[] {
  const avail = new Set(available);
  const saved = layout.order.filter((id) => avail.has(id));
  const savedSet = new Set(saved);
  return [...saved, ...available.filter((id) => !savedSet.has(id))];
}

// ---------------------------------------------------------------- cells

/** The File cell tells about a track that is not OK (integrity, suspect analysis) while those columns are hidden. */
function fileFlag(trk: TrackRow, visible: Record<string, boolean>): React.ReactNode {
  const badIntegrity = ["corrupt", "error"].includes(trk.integrity.status);
  const verdict = trk.analysis.data?.verdict;
  if (badIntegrity && !visible["_integrity"])
    return (
      <span title={integrityTitle(trk.integrity)} data-testid="file-flag" data-integrity={trk.integrity.status} className="shrink-0">
        <IntegrityIcon status={trk.integrity.status} />
      </span>
    );
  if (isSuspectVerdict(verdict) && !visible["_analysis"])
    return (
      <span title={VERDICT_LABEL[verdict as string]} data-testid="file-flag" data-analysis={verdict} className="shrink-0">
        <VerdictIcon verdict={verdict as string} />
      </span>
    );
  return null;
}

function isModified(t: TrackRow, key: string): boolean {
  const f = key.toUpperCase();
  return t.modified_keys.some((m) => m.toUpperCase() === f);
}

/** A tag cell: marked (indigo bar on the cell, tooltip = the original) when different from the file, ghost when removed. */
export function TagCell({ track, tagKey }: { track: TrackRow; tagKey: string }) {
  const t = useT();
  const cur = lookup(track.tags, tagKey);
  const orig = lookup(track.original_tags, tagKey);
  const modified = isModified(track, tagKey);
  const val = formatValues(cur);
  const isDisc = tagKey.toUpperCase() === "DISCNUMBER";
  if (!val && !modified && isDisc && track.suggested_disc !== null) {
    return (
      <span className="text-amber-700 dark:text-amber-400" title={t("workspace.proposedFromFolder", { folder: track.disc_folder ?? "" })}>
        {track.suggested_disc}*
      </span>
    );
  }
  if (!val && !modified && isRequiredTag(tagKey))
    return (
      <span className="block w-full truncate rounded bg-amber-100 px-1 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300" title={t("status.requiredEmpty", { tag: tagKey.toUpperCase() })} data-missing="1">
        <span aria-hidden className="group-hover/cell:hidden">—</span>
        <span aria-hidden className="hidden group-hover/cell:inline">{t("workspace.addHover")}</span>
        <span className="sr-only">{t("status.requiredEmpty", { tag: tagKey.toUpperCase() })}</span>
      </span>
    );
  const title = modified ? t("workspace.originalValue", { value: orig ? formatValues(orig) : t("workspace.absent") }) : undefined;
  if (!val && modified && orig) {
    return (
      <span title={title} className="block truncate rounded bg-red-50 px-1 text-zinc-500 dark:text-zinc-400 line-through dark:bg-red-950/40" data-removed="1">
        {formatValues(orig)}
      </span>
    );
  }
  return (
    <span
      title={title}
      data-modified={modified ? "1" : undefined}
      className="block truncate"
    >
      {val}
    </span>
  );
}

function CoverCell({ track, mismatch }: { track: TrackRow; mismatch: boolean }) {
  const t = useT();
  const pic = track.pictures.find((p) => p.type === 3) ?? track.pictures[0];
  const changed = track.pictures_modified;
  return (
    <span
      className="flex items-center gap-1"
      title={
        mismatch
          ? t("workspace.theTracksOf")
          : changed
            ? t("workspace.coverChangedFrom")
            : undefined
      }
    >
      {pic ? (
        <img
          src={api.pictureUrl(pic.hash, 64)}
          alt=""
          loading="lazy"
          className={`h-6 w-6 rounded object-cover ${changed ? "ring-2 ring-indigo-400" : ""}`}
          data-cover-hash={pic.hash}
        />
      ) : (
        <span className="flex h-6 w-6 items-center justify-center rounded bg-zinc-200 text-zinc-500 dark:text-zinc-400 dark:bg-zinc-800" title={t("workspace.noCover")}>
          <ImageIcon size={14} aria-hidden />
        </span>
      )}
      {track.pictures.length > 1 && <span className="text-xs text-zinc-500 dark:text-zinc-400">+{track.pictures.length - 1}</span>}
      {mismatch && (
        <span className="text-amber-700 dark:text-amber-400" data-testid="cover-mismatch" role="img" aria-label={t("workspace.differentCoversIn")}>
          <AlertTriangle size={14} aria-hidden />
        </span>
      )}
    </span>
  );
}

type Move = "down" | "right" | "left" | "none" | "blur";

function CellEditor({
  initial,
  onDone,
}: {
  initial: string;
  onDone: (text: string | null, move: Move) => void;
}) {
  const done = useRef(false);
  const ref = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.setSelectionRange(el.value.length, el.value.length);
  }, []);
  const finish = (text: string | null, move: Move) => {
    if (done.current) return;
    done.current = true;
    onDone(text, move);
  };
  return (
    <input
      ref={ref}
      defaultValue={initial}
      data-testid="cell-editor"
      className="h-6 w-full rounded border border-indigo-500 bg-white px-1 text-sm outline-none dark:bg-zinc-950"
      onClick={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        const val = (e.target as HTMLInputElement).value;
        if (e.key === "Enter") {
          e.preventDefault();
          e.stopPropagation();
          finish(val, "down");
        } else if (e.key === "Tab") {
          e.preventDefault();
          e.stopPropagation();
          finish(val, e.shiftKey ? "left" : "right");
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          finish(null, "none");
        } else e.stopPropagation();
      }}
      onBlur={(e) => finish(e.target.value, "blur")}
    />
  );
}

// ---------------------------------------------------------------- grid

type Item = { kind: "group"; albumId: number; name: string; ids: number[] } | { kind: "row"; row: Row<TrackRow> };

interface CellPos {
  id: number;
  col: string;
}

export function TrackGrid({
  originals,
  tracks,
  knownKeys,
  mode,
  groupByAlbum,
  showAlbumHeaders = true,
  selection,
  onSelectionChange,
  onEditStart,
  actions,
  layout,
  onLayoutChange,
  onColumnAction,
  onRowAction,
  onSpectrogram,
  onPlay,
  onOrder,
}: TrackGridProps) {
  const t = useT();
  const exportHints = useGridExportHints(tracks);
  const hintWidth = useCallback((key?: string) =>
    key && exportHints?.has(key.toUpperCase()) ? 27 : 0, [exportHints]);
  const keysSig = (knownKeys ?? unionKeys(tracks)).join("\u0001");
  const { custom, pathAfterTitle } = layout;
  const defs = useMemo(
    () => defaultColumnIds(mode, keysSig ? keysSig.split("\u0001") : [], { custom, pathAfterTitle }, { grouped: groupByAlbum, headers: showAlbumHeaders }, originals),
    [mode, keysSig, custom, pathAfterTitle, groupByAlbum, showAlbumHeaders, originals],
  );
  const metaById = useMemo(() => {
    const m = new Map<string, ColMeta>();
    for (const d of defs) {
      const preview = originals.find(o => o.id === d.id);
      if (preview) m.set(d.id, { kind: "original", preview, label: d.id.slice(8) + " ↗" });
      else if (d.key !== undefined)
        m.set(d.id, { kind: "tag", tagKey: d.key, label: FIXED_LABELS[d.key.toUpperCase()] ?? d.key });
      else if (d.id === "_cover") m.set(d.id, { kind: "cover", label: t("common.cover") });
      else if (d.id === "_file") m.set(d.id, { kind: "file", label: t("common.file") });
      else if (d.id === "_album") m.set(d.id, { kind: "album", label: t("common.album") });
      else if (d.id === "_integrity") m.set(d.id, { kind: "integrity", label: t("workspace.integrity") });
      else if (d.id === "_analysis") m.set(d.id, { kind: "analysis", label: t("common.analysis") });
      else m.set(d.id, { kind: "path", label: t("common.path") });
    }
    return m;
  }, [defs]);

  const columns = useMemo<ColumnDef<TrackRow>[]>(
    () =>
      defs.map((d) => {
        const meta = metaById.get(d.id) as ColMeta;
        const accessor = (t: TrackRow): string => {
          switch (meta.kind) {
            case "original": return projectedOriginal(t, meta.preview!.base);
            case "tag": {
              const v = formatValues(lookup(t.tags, meta.tagKey as string));
              if (v === "" && (meta.tagKey as string).toUpperCase() === "DISCNUMBER" && t.suggested_disc !== null)
                return String(t.suggested_disc);
              return v;
            }
            case "file":
              return t.filename;
            case "album":
              return t.album_name ?? "";
            case "path":
              return t.rel_path;
            case "integrity":
              return t.integrity.status;
            case "analysis":
              return t.analysis.data ? `${t.analysis.data.verdict} ${String(t.analysis.data.cutoff_hz ?? 0).padStart(6, "0")}` : t.analysis.status;
            default:
              return t.pictures[0]?.hash ?? "";
          }
        };
        return {
          id: d.id,
          header: meta.label,
          size:
            meta.kind === "tag"
              ? tagWidth(meta.tagKey as string, meta.label, hintWidth(meta.tagKey))
              : meta.kind === "cover"
                ? 72
                : Math.max(headerWidth(meta.label), meta.kind === "analysis" ? 200 : meta.kind === "integrity" ? 150 : meta.kind === "path" ? 320 : meta.kind === "album" ? 200 : 260),
          minSize: meta.kind === "cover" ? 56 : COL_DRAG_MIN,
          maxSize: COL_DRAG_MAX,
          accessorFn: accessor,
          sortingFn: (a, b, id) => naturalCompare(String(a.getValue(id)), String(b.getValue(id))),
          sortUndefined: "last",
          meta,
        } satisfies ColumnDef<TrackRow>;
      }),
    [defs, metaById, hintWidth],
  );

  const columnOrder = useMemo(() => orderedColumnIds(layout, defs.map((d) => d.id)), [layout, defs]);
  const multidisc = useMemo(() => isMultiDisc(tracks), [tracks]);
  const columnVisibility = useMemo(() => Object.fromEntries(defs.map((d) => [d.id, !isColumnHidden(layout, d.id, multidisc)])), [defs, layout, multidisc]);
  const [sorting, setSorting] = useState<SortingState>([]);

  // Column widths: TanStack's resizing state (applied live while dragging), saved into the layout when a drag ends.
  const [sizing, setSizing] = useState<ColumnSizingState>(() => layout.widths ?? {});
  const sizingRef = useRef<ColumnSizingState>(sizing);
  const [sizingInfo, setSizingInfo] = useState<ColumnSizingInfoState>({
    startOffset: null,
    startSize: null,
    deltaOffset: null,
    deltaPercentage: null,
    isResizingColumn: false,
    columnSizingStart: [],
  });
  const sizingInfoRef = useRef(sizingInfo);
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const applySizing = (next: ColumnSizingState) => {
    sizingRef.current = next;
    setSizing(next);
  };
  const saveWidths = () => {
    const widths = sizingRef.current;
    if (JSON.stringify(widths) !== JSON.stringify(layoutRef.current.widths ?? {})) onLayoutChange({ ...layoutRef.current, widths });
  };
  // the layout changed from outside (e.g. "Reset widths" in the Columns menu)
  useEffect(() => {
    const w = layout.widths ?? {};
    if (JSON.stringify(w) !== JSON.stringify(sizingRef.current)) applySizing(w);
  }, [layout.widths]);

  const table = useReactTable({
    data: tracks,
    columns,
    state: { sorting, columnOrder, columnVisibility, columnSizing: sizing, columnSizingInfo: sizingInfo },
    onSortingChange: setSorting,
    enableColumnResizing: true,
    columnResizeMode: "onChange",
    onColumnSizingChange: (u) => applySizing(typeof u === "function" ? u(sizingRef.current) : u),
    onColumnSizingInfoChange: (u) => {
      const prev = sizingInfoRef.current;
      const next = typeof u === "function" ? u(prev) : u;
      sizingInfoRef.current = next;
      setSizingInfo(next);
      if (prev.isResizingColumn && !next.isResizingColumn) saveWidths();
    },
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: (t) => String(t.id),
    enableSortingRemoval: true,
    sortDescFirst: false,
  });
  const rows = table.getRowModel().rows;
  const leafCols = table.getVisibleLeafColumns();
  const colIds = useMemo(() => leafCols.map((c) => c.id), [leafCols]);
  const headerById = new Map(table.getHeaderGroups().flatMap((g) => g.headers).map((h) => [h.column.id, h]));
  /** the identity column (Album in the all-tracks view, File in an album) is pinned next to the checkboxes */
  const identityId = defs.some((d) => d.id === "_album") ? "_album" : "_file";

  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const anchor = useRef<number | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState<CellPos | null>(null);
  const [editing, setEditing] = useState<{ pos: CellPos; seed: string; initial: string[] } | null>(null);
  const [multi, setMulti] = useState<{ pos: CellPos; anchor: Anchor; values: string[] } | null>(null);
  const [colMenu, setColMenu] = useState<{ colId: string; anchor: Anchor } | null>(null);
  const [ctxMenu, setCtxMenu] = useState<{ anchor: Anchor; id: number } | null>(null);
  const [dragCol, setDragCol] = useState<string | null>(null);
  /** copied cells (marching ants) */
  const [copied, setCopied] = useState<{ ids: ReadonlySet<number>; col: string } | null>(null);
  const qc = useQueryClient();
  const wsLoaded = useWorkspaceLoaded();
  // album summaries for the status pill of the group headers (DESIGN 18.13)
  const albumList = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: wsLoaded });
  const albumById = useMemo(() => new Map((albumList.data ?? []).map((a) => [a.id, a] as const)), [albumList.data]);

  const grouped = mode === "all" && !!groupByAlbum;
  const items = useMemo<Item[]>(() => {
    if (!grouped) return rows.map((row) => ({ kind: "row", row }));
    // sort within each album: bucket the (possibly sorted) rows, albums in data order
    const order: number[] = [];
    const buckets = new Map<number, Row<TrackRow>[]>();
    for (const t of tracks) if (!buckets.has(t.album_id)) (buckets.set(t.album_id, []), order.push(t.album_id));
    for (const row of rows) buckets.get(row.original.album_id)?.push(row);
    const out: Item[] = [];
    for (const aid of order) {
      const list = buckets.get(aid) ?? [];
      const first = list[0]?.original;
      if (showAlbumHeaders) {
        out.push({ kind: "group", albumId: aid, name: first?.album_name ?? first?.album_folder ?? "", ids: list.map((r) => r.original.id) });
        if (collapsed.has(aid)) continue;
      }
      for (const row of list) out.push({ kind: "row", row });
    }
    return out;
  }, [rows, tracks, grouped, showAlbumHeaders, collapsed]);

  const visibleIds = useMemo(() => items.flatMap((i) => (i.kind === "row" ? [i.row.original.id] : [])), [items]);
  useEffect(() => {
    if (active && (!visibleIds.includes(active.id) || !colIds.includes(active.col))) setActive(null);
  }, [active, visibleIds, colIds]);
  const rowById = useMemo(() => new Map(tracks.map((t) => [t.id, t])), [tracks]);
  const onOrderRef = useRef(onOrder);
  onOrderRef.current = onOrder;
  const idsSig = visibleIds.join(",");
  useEffect(() => {
    onOrderRef.current?.(visibleIds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idsSig]);

  // albums whose tracks do not all share the same cover
  const coverMismatch = useMemo(() => {
    const sigs = new Map<number, Set<string>>();
    for (const t of tracks) {
      const p = t.pictures.find((x) => x.type === 3) ?? t.pictures[0];
      const s = sigs.get(t.album_id) ?? new Set<string>();
      s.add(p?.hash ?? "");
      sigs.set(t.album_id, s);
    }
    return new Set([...sigs].filter(([, s]) => s.size > 1).map(([a]) => a));
  }, [tracks]);

  const virt = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => (items[i]?.kind === "group" ? GROUP_H : ROW_H),
    overscan: 14,
    scrollPaddingStart: HEADER_H,
  });

  const totalWidth = CHECK_W + leafCols.reduce((n, c) => n + c.getSize(), 0);
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selection.has(id));
  const selectedOrdered = useMemo(() => visibleIds.filter((id) => selection.has(id)), [visibleIds, selection]);

  // ---------------------------------------------------------------- selection

  const selectRange = (from: number, to: number, base?: ReadonlySet<number>) => {
    const a = visibleIds.indexOf(from);
    const b = visibleIds.indexOf(to);
    if (a < 0 || b < 0) return false;
    const range = visibleIds.slice(Math.min(a, b), Math.max(a, b) + 1);
    onSelectionChange(new Set([...(base ?? []), ...range]), true);
    return true;
  };

  const cellClick = (e: MouseEvent, id: number, col: string) => {
    focusGrid();
    setActive({ id, col });
    const additive = e.metaKey || e.ctrlKey;
    if (e.shiftKey && anchor.current !== null) {
      if (selectRange(anchor.current, id, additive ? selection : undefined)) return;
    }
    anchor.current = id;
    if (additive) {
      const next = new Set(selection);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      onSelectionChange(next, true);
    } else onSelectionChange(new Set([id]));
  };

  const toggleOne = (id: number) => {
    const next = new Set(selection);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    anchor.current = id;
    onSelectionChange(next, true);
  };

  const toggleGroup = (ids: number[]) => {
    const all = ids.every((i) => selection.has(i));
    const next = new Set(selection);
    for (const i of ids) {
      if (all) next.delete(i);
      else next.add(i);
    }
    onSelectionChange(next, true);
  };

  const toggleAll = () => onSelectionChange(allSelected ? new Set() : new Set(visibleIds), true);

  // ---------------------------------------------------------------- navigation

  const focusGrid = () => scrollRef.current?.focus({ preventScroll: true });

  const reveal = useCallback(
    (pos: CellPos) => {
      const idx = items.findIndex((i) => i.kind === "row" && i.row.original.id === pos.id);
      if (idx >= 0) virt.scrollToIndex(idx);
      const sc = scrollRef.current;
      const head = sc?.querySelector<HTMLElement>(`[data-col-head="${CSS.escape(pos.col)}"]`);
      if (sc && head) {
        const left = head.offsetLeft;
        const right = left + head.offsetWidth;
        // the checkbox and identity columns are sticky: a cell must not be revealed under them
        const idHead = sc.querySelector<HTMLElement>(`[data-col-head="${identityId}"]`);
        const pinned = CHECK_W + (idHead && getComputedStyle(idHead).position === "sticky" && pos.col !== identityId ? idHead.offsetWidth : 0);
        if (pos.col === identityId) sc.scrollLeft = 0;
        else if (left < sc.scrollLeft + pinned) sc.scrollLeft = Math.max(0, left - pinned);
        else if (right > sc.scrollLeft + sc.clientWidth) sc.scrollLeft = right - sc.clientWidth + 8;
      }
    },
    [items, virt, identityId],
  );

  const moveActive = (dr: number, dc: number, extend: boolean) => {
    if (visibleIds.length === 0 || colIds.length === 0) return;
    const cur = active ?? { id: visibleIds[0] as number, col: colIds[0] as string };
    const ri = Math.max(0, visibleIds.indexOf(cur.id));
    const ci = Math.max(0, colIds.indexOf(cur.col));
    const nr = Math.min(visibleIds.length - 1, Math.max(0, ri + dr));
    const nc = Math.min(colIds.length - 1, Math.max(0, ci + dc));
    const pos = { id: visibleIds[nr] as number, col: colIds[nc] as string };
    setActive(pos);
    if (dr !== 0 || !active) {
      if (extend) {
        const from = anchor.current ?? cur.id;
        anchor.current = from;
        selectRange(from, pos.id);
      } else {
        anchor.current = pos.id;
        onSelectionChange(new Set([pos.id]));
      }
    }
    reveal(pos);
  };

  // ---------------------------------------------------------------- editing

  const isEditable = (col: string) => metaById.get(col)?.kind === "tag";

  const startEdit = (pos: CellPos, seed?: string, anchorEl?: Element | null) => {
    const meta = metaById.get(pos.col);
    const t = rowById.get(pos.id);
    if (!meta || meta.kind !== "tag" || !t) return;
    onEditStart();
    reveal(pos);
    const values = lookup(t.tags, meta.tagKey as string);
    if (seed === undefined && needsListEditor(values)) {
      const el = anchorEl ?? scrollRef.current?.querySelector(`[data-cell="${pos.id}:${CSS.escape(pos.col)}"]`);
      setMulti({ pos, anchor: el ? anchorOf(el) : { x: 200, y: 200 }, values: values ?? [] });
      return;
    }
    setActive(pos);
    setEditing({ pos, seed: seed ?? formatValues(values), initial: values ?? [] });
  };

  /** a tag edit: the copy outline goes away (the paste itself calls `actions.edit` directly) */
  const edit = (items: EditItem[], label?: Msg) => {
    setCopied(null);
    return actions.edit(items, label);
  };

  const commitValues = async (pos: CellPos, values: string[], initial: string[]) => {
    const meta = metaById.get(pos.col);
    const row = rowById.get(pos.id);
    if (!meta || meta.kind !== "tag" || !row) return;
    const key = meta.tagKey as string;
    const cur = lookup(row.tags, key) ?? [];
    if (cur.join("\u0000") === values.join("\u0000")) return;
    await edit(
      [{ track_id: pos.id, expected_title: key.toUpperCase() === "TITLE" ? initial : undefined, ops: [values.length ? { op: "set", key, values } : { op: "remove", key }] }],
      values.length ? { code: "label.edit_key", params: { key } } : { code: "label.op_remove", params: { key } },
    );
  };

  const finishEdit = (pos: CellPos, text: string | null, move: Move) => {
    setEditing(null);
    if (move !== "blur") focusGrid();
    if (text !== null && editing && text !== formatValues(editing.initial)) {
      void commitValues(pos, parseValues(text), editing.initial);
    }
    if (move === "down") moveActive(1, 0, false);
    else if (move === "right") moveActive(0, 1, false);
    else if (move === "left") moveActive(0, -1, false);
  };

  // ---------------------------------------------------------------- keyboard / clipboard

  const targetIds = (): number[] =>
    selectedOrdered.length > 0 ? selectedOrdered : active ? [active.id] : [];

  const clearActiveColumn = () => {
    const col = active?.col;
    const meta = col ? metaById.get(col) : undefined;
    if (!meta || meta.kind !== "tag") return;
    const key = meta.tagKey as string;
    const ids = targetIds().filter((id) => lookup(rowById.get(id)?.tags ?? {}, key) !== undefined);
    if (ids.length === 0) return;
    void removeTag(ids, key);
  };

  /** Remove a tag from the given tracks as one undo step, with a toast offering "Annulla modifica". */
  const removeTag = async (ids: number[], key: string) => {
    const result = await edit(ids.map((id) => ({ track_id: id, ops: [{ op: "remove", key }] })), { code: "label.op_remove", params: { key } });
    if (result) toastUndoable(qc, result, t("workspace.keyRemovedFromTracks", { key, n: ids.length }));
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (editing || multi || e.target !== e.currentTarget || e.defaultPrevented) return;
    const meta = e.metaKey || e.ctrlKey;
    if (meta) {
      if (e.key.toLowerCase() === "a") {
        e.preventDefault();
        onSelectionChange(new Set(visibleIds), true);
      }
      return;
    }
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        moveActive(1, 0, e.shiftKey);
        break;
      case "ArrowUp":
        e.preventDefault();
        moveActive(-1, 0, e.shiftKey);
        break;
      case "ArrowRight":
        e.preventDefault();
        moveActive(0, 1, false);
        break;
      case "ArrowLeft":
        e.preventDefault();
        moveActive(0, -1, false);
        break;
      case "Tab": {
        const col = active ? colIds.indexOf(active.col) : -1;
        const direction = e.shiftKey ? -1 : 1;
        if (col < 0 || !colIds[col + direction]) return;
        e.preventDefault();
        moveActive(0, direction, false);
        break;
      }
      case "Enter":
      case "F2":
        e.preventDefault();
        if (active) startEdit(active);
        break;
      case "Delete":
      case "Backspace":
        e.preventDefault();
        clearActiveColumn();
        break;
      case "Escape":
        if (copied) setCopied(null);
        else {
          setActive(null);
          anchor.current = null;
          if (selection.size > 0) onSelectionChange(new Set());
        }
        break;
      case "/":
        // The workbench handles the filter shortcut. CellEditor receives literal slashes.
        break;
      default:
        if (e.key.length === 1 && !e.altKey && active && isEditable(active.col)) {
          e.preventDefault();
          startEdit(active, e.key);
        }
    }
  };

  const cellText = (t: TrackRow, col: string): string => {
    const meta = metaById.get(col);
    if (!meta) return "";
    if (meta.preview) return projectedOriginal(t, meta.preview.base);
    if (meta.kind === "tag") return formatValues(lookup(t.tags, meta.tagKey as string));
    if (meta.kind === "file") return t.filename;
    if (meta.kind === "album") return t.album_name ?? "";
    if (meta.kind === "path") return t.rel_path;
    if (meta.kind === "analysis") return t.analysis.data ? `${t.analysis.data.title}: ${t.analysis.data.explanation}` : t.analysis.status;
    if (meta.kind === "integrity") return t.integrity.message ? `${t.integrity.status}: ${tMsg(t.integrity.message)}` : t.integrity.status;
    return "";
  };

  const isCellEditable = (col: string) => {
    const k = metaById.get(col)?.kind;
    return k === "tag" || k === "cover";
  };

  const frontPicture = (t: TrackRow) => t.pictures.find((p) => p.type === 3) ?? t.pictures[0];

  /** Rows a copy refers to: the selection if the active cell is inside it, else the active cell. */
  const copyRowIds = (): number[] => {
    if (!active) return [];
    return selectedOrdered.length > 1 && selection.has(active.id) ? selectedOrdered : [active.id];
  };

  /** Copies the active column of the target rows (system clipboard text + internal rich payload). */
  const copyCells = (): string | null => {
    const ids = copyRowIds();
    const col = active?.col;
    if (!col || ids.length === 0) return null;
    const meta = metaById.get(col);
    const cells: ClipCell[][] = [];
    const texts: string[][] = [];
    for (const id of ids) {
      const t = rowById.get(id) as TrackRow;
      if (meta?.kind === "cover") {
        const p = frontPicture(t);
        cells.push([p ? { kind: "cover", hash: p.hash, width: p.width, height: p.height } : { kind: "empty", from: "cover" }]);
        texts.push([p ? coverText(p.width, p.height) : ""]);
      } else if (meta?.kind === "tag") {
        const values = lookup(t.tags, meta.tagKey as string) ?? [];
        cells.push([values.length ? { kind: "tag", values: [...values] } : { kind: "empty", from: "tag" }]);
        texts.push([formatValues(values)]);
      } else {
        const v = cellText(t, col);
        cells.push([v === "" ? { kind: "empty" } : { kind: "text", value: v }]);
        texts.push([v]);
      }
    }
    const text = toTsv(texts);
    setClipboardPayload({ text, cells });
    setCopied({ ids: new Set(ids), col });
    toast(`${ids.length === 1 ? t("workspace.copied1Value") : t("workspace.copiedNValues", { n: ids.length })} (${meta?.label ?? col})`);
    return text;
  };

  const onCopy = (e: ClipboardEvent<HTMLDivElement>) => {
    if (editing || multi || isTextEntry(e.target)) return;
    if (!active) return;
    const text = copyCells();
    if (text === null) return;
    e.preventDefault();
    e.clipboardData.setData("text/plain", text);
  };

  /** Pastes `cells` into the active column (and the editable ones on its right) as ONE changeset. */
  const pasteCells = async (cells: ClipCell[][]) => {
    if (cells.length === 0 || cells.every((r) => r.length === 0)) return;
    const start = active ?? (selectedOrdered[0] !== undefined ? { id: selectedOrdered[0], col: colIds.find(isCellEditable) ?? "" } : null);
    if (!start || !start.col) {
      toast(t("workspace.selectACell"), "error");
      return;
    }
    const col0 = colIds.indexOf(start.col);
    if (!isCellEditable(start.col)) {
      toast(t("workspace.columnReadOnly", { name: metaById.get(start.col)?.label ?? "" }), "error");
      return;
    }
    const rightCols = colIds.slice(col0);
    const targetCols = rightCols.filter(isCellEditable);
    const width = Math.max(...cells.map((r) => r.length));
    const skippedReadOnly = rightCols.slice(0, width).some((c) => !isCellEditable(c)) && rightCols.length >= width;
    const inSel = selectedOrdered.length > 1 && selection.has(start.id);
    const targets = inSel ? selectedOrdered : visibleIds.slice(Math.max(0, visibleIds.indexOf(start.id)));
    const fill = inSel && cells.length === 1;
    const n = fill ? targets.length : Math.min(cells.length, targets.length);

    const byTrack = new Map<number, EditItem>();
    let mismatch: string | null = null;
    for (let r = 0; r < n; r++) {
      const row = cells[fill ? 0 : r] as ClipCell[];
      const id = targets[r] as number;
      const t = rowById.get(id);
      if (!t) continue;
      for (let c = 0; c < row.length && c < targetCols.length; c++) {
        const cell = row[c] as ClipCell;
        const meta = metaById.get(targetCols[c] as string) as ColMeta;
        const item = byTrack.get(id) ?? { track_id: id, ops: [] };
        if (meta.kind === "cover") {
          if (cell.kind === "cover") item.pictures = { action: "set_front", hash: cell.hash };
          else if (cell.kind === "empty" && cell.from === "cover") item.pictures = { action: "remove_front" };
          else {
            mismatch = coverOnlyMsg();
            continue;
          }
        } else {
          const key = meta.tagKey as string;
          let values: string[];
          if (cell.kind === "tag") values = cell.values;
          else if (cell.kind === "text") values = cell.value.trim() === "" ? [] : [cell.value.trim()];
          else if (cell.kind === "empty" && cell.from !== "cover") values = [];
          else {
            mismatch = noCoverInTagMsg();
            continue;
          }
          const op: TagOp = values.length ? { op: "set", key, values } : { op: "remove", key };
          item.ops.push(op);
        }
        byTrack.set(id, item);
      }
    }
    if (mismatch) toast(mismatch, "error");
    const items = [...byTrack.values()];
    if (items.length === 0) {
      if (!mismatch) toast(t("workspace.nothingToPaste"), "warn");
      return;
    }
    if (skippedReadOnly) toast(t("workspace.readOnlyColumns"), "warn");
    else if (inSel && !fill && cells.length !== targets.length)
      toast(t("workspace.pastedNOnM", { n, m: targets.length }), "warn");
    const result = await actions.edit(items, { code: "label.paste_rows", params: { n: items.length } });
    if (result) toastUndoable(qc, result, t("workspace.pastedInRows", { n: items.length }), t("workspace.pasteUndone"));
  };

  /** Pasting an image from the system clipboard into the cover column: upload, then apply. */
  const pasteImage = async (file: File) => {
    try {
      const pic = await api.uploadPicture(file);
      await pasteCells([[{ kind: "cover", hash: pic.hash, width: pic.width, height: pic.height }]]);
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const onPaste = (e: ClipboardEvent<HTMLDivElement>) => {
    if (editing || multi || isTextEntry(e.target)) return;
    e.preventDefault();
    const image = [...(e.clipboardData.files ?? [])].find((f) => f.type.startsWith("image/"));
    if (image && active && metaById.get(active.col)?.kind === "cover") {
      void pasteImage(image);
      return;
    }
    void pasteCells(cellsFromText(e.clipboardData.getData("text/plain")));
  };

  /** Context-menu copy / paste (no ClipboardEvent: system clipboard when allowed, else internal). */
  const menuCopy = async () => {
    const text = copyCells();
    if (text === null) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      /* the internal clipboard still works inside the app */
    }
  };
  const menuPaste = async () => {
    let text: string | null = null;
    try {
      text = await navigator.clipboard.readText();
    } catch {
      /* permission denied / unsupported: fall back to the internal clipboard */
    }
    // an empty system clipboard may just be a copied empty cell: fall back to the internal one
    if (!text) text = getClipboardPayload()?.text ?? "";
    await pasteCells(cellsFromText(text));
  };

  // ---------------------------------------------------------------- columns UI

  const sortState = (id: string) => sorting.find((s) => s.id === id);
  const toggleSort = (id: string) => {
    const s = sortState(id);
    setSorting(!s ? [{ id, desc: false }] : !s.desc ? [{ id, desc: true }] : []);
  };
  const setHidden = (id: string) => onLayoutChange({ ...withHidden(layout, id, true), order: columnOrder });
  const setWidth = (id: string, w: number) => {
    applySizing({ ...sizingRef.current, [id]: Math.round(w) });
    saveWidths();
  };
  /** Width that shows the header and the widest visible cell, up to COL_FIT_MAX. */
  const autoFit = (id: string) => {
    const meta = metaById.get(id);
    if (!meta) return;
    let w = headerWidth(meta.label) + hintWidth(meta.tagKey);
    if (meta.kind === "cover") w = 72;
    else if (meta.kind === "analysis") w = Math.max(w, 200);
    else if (meta.kind === "integrity") w = Math.max(w, 150);
    else {
      const font = meta.kind === "tag" || meta.kind === "album" ? `14px ${bodyFamily()}` : `12px ${MONO_FONT}`;
      let widest = 0;
      for (const r of rows) widest = Math.max(widest, textWidth(cellText(r.original, id), font));
      w = Math.max(w, Math.ceil(widest) + CELL_CHROME);
    }
    setWidth(id, Math.min(COL_FIT_MAX, Math.max(COL_MIN, w)));
  };
  const onHandleKey = (e: KeyboardEvent, c: { id: string; getSize: () => number }) => {
    const step = e.shiftKey ? 40 : 10;
    e.stopPropagation(); // the grid's own shortcuts (typing starts a cell edit) must not fire from the handle
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      e.stopPropagation();
      setWidth(c.id, Math.min(COL_DRAG_MAX, Math.max(COL_DRAG_MIN, c.getSize() + (e.key === "ArrowRight" ? step : -step))));
    } else if (e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      autoFit(c.id);
    }
  };
  const moveColumn = (id: string, dir: -1 | 1) => {
    const visible = colIds;
    const i = visible.indexOf(id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= visible.length) return;
    const order = [...columnOrder];
    const a = order.indexOf(id);
    const b = order.indexOf(visible[j] as string);
    order.splice(a, 1);
    order.splice(b, 0, id);
    onLayoutChange({ ...layout, order });
  };
  const dropColumn = (target: string) => {
    if (!dragCol || dragCol === target) return;
    const order = columnOrder.filter((c) => c !== dragCol);
    const at = order.indexOf(target);
    const from = columnOrder.indexOf(dragCol);
    const to = columnOrder.indexOf(target);
    order.splice(from < to ? at + 1 : at, 0, dragCol);
    onLayoutChange({ ...layout, order });
    setDragCol(null);
  };

  const clearColumn = (key: string, scope: "all" | "selected") => {
    const ids = (scope === "all" ? visibleIds : selectedOrdered).filter(
      (id) => lookup(rowById.get(id)?.tags ?? {}, key) !== undefined,
    );
    if (ids.length === 0) {
      toast(t("workspace.noTrackHasTag", { key }), "warn");
      return;
    }
    void removeTag(ids, key);
  };

  const menuMeta = colMenu ? metaById.get(colMenu.colId) : undefined;
  const menuKey = menuMeta?.tagKey;

  const ctxIds = ctxMenu ? (selection.has(ctxMenu.id) ? selectedOrdered : [ctxMenu.id]) : [];
  const copyRows = async () => {
    const cols = colIds.filter((c) => metaById.get(c)?.kind !== "cover");
    const text = toTsv(ctxIds.map((id) => cols.map((c) => cellText(rowById.get(id) as TrackRow, c))));
    try {
      await navigator.clipboard.writeText(text);
      toast(t("workspace.copiedNRows", { n: ctxIds.length }));
    } catch {
      toast(t("workspace.copyToClipboard"), "error");
    }
  };

  // ---------------------------------------------------------------- render

  return (
    <div
      ref={scrollRef}
      tabIndex={0}
      onKeyDown={onKeyDown}
      onCopy={onCopy}
      onPaste={onPaste}
      className="card max-h-[70vh] min-h-[200px] overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
      data-testid="track-grid"
      role="grid"
      aria-label={t("ui.trackList")}
      aria-multiselectable="true"
      aria-colcount={leafCols.length + 1}
      aria-rowcount={items.length + 1}
      aria-activedescendant={active && virt.getVirtualItems().some(({ index }) => {
        const item = items[index];
        return item?.kind === "row" && item.row.original.id === active.id;
      }) ? `cell-${active.id}-${active.col}` : undefined}
    >
      <div style={{ width: totalWidth, minWidth: "100%" }}>
        <div
          className="sticky top-0 z-10 flex border-b border-zinc-200 bg-zinc-100 text-xs uppercase tracking-wide text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400"
          role="row" aria-rowindex={1}
          style={{ height: HEADER_H }}
        >
          <div role="columnheader" className="sticky left-0 z-[2] flex shrink-0 items-center justify-center bg-zinc-100 dark:bg-zinc-800" style={{ width: CHECK_W }}>
            <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label={t("workspace.selectAll")} />
          </div>
          {leafCols.map((c) => {
            const meta = c.columnDef.meta as ColMeta;
            const s = sortState(c.id);
            const header = headerById.get(c.id);
            return (
              <div
                key={c.id}
                role="columnheader"
                aria-sort={s ? (s.desc ? "descending" : "ascending") : undefined}
                data-col-head={c.id}
                draggable={!sizingInfo.isResizingColumn}
                onDragStart={() => setDragCol(c.id)}
                onDragOver={(e) => dragCol && e.preventDefault()}
                onDrop={() => dropColumn(c.id)}
                onDragEnd={() => setDragCol(null)}
                style={{ width: c.getSize(), ...(c.id === identityId ? { left: CHECK_W } : {}) }}
                className={`relative flex h-full shrink-0 items-center gap-1 px-2 font-medium ${dragCol === c.id ? "opacity-50" : ""} ${
                  c.id === identityId ? `sm:sticky z-[2] max-sm:!left-auto bg-zinc-100 dark:bg-zinc-800 ${STICKY_EDGE}` : ""
                }`}
              >
                <button className="min-w-0 flex-1 truncate text-left uppercase" onClick={() => toggleSort(c.id)} title={meta.preview ? t("workspace.originalPreview", { profile: meta.preview.profile, destinations: meta.preview.destinations }) : meta.kind === "analysis" ? `${t("workspace.sortBy", { name: meta.label })}\n${t("analysisLevels.tip")}` : t("workspace.sortBy", { name: meta.label })}>
                  {meta.kind === "cover" ? <ImageIcon size={14} aria-label={meta.label} className="inline" /> : meta.label}
                  {meta.kind === "tag" && (
                    <Pencil size={11} aria-hidden className="ml-1 inline text-zinc-400 dark:text-zinc-500" data-testid="edit-mark" />
                  )}
                  {s && (s.desc ? <ArrowDown size={12} aria-hidden className="ml-1 inline" /> : <ArrowUp size={12} aria-hidden className="ml-1 inline" />)}
                </button>
                {meta.tagKey && <ExportHint field={meta.tagKey} summary={exportHints?.get(meta.tagKey.toUpperCase())} />}
                <button
                  className="rounded px-1 text-zinc-500 dark:text-zinc-400 hover:bg-zinc-200 dark:hover:bg-zinc-700"
                  aria-haspopup="menu"
                  aria-label={t("workspace.columnMenuOf", { name: meta.label })}
                  data-testid={`colmenu-${c.id}`}
                  onClick={(e) => setColMenu({ colId: c.id, anchor: anchorOf(e.currentTarget) })}
                >
                  <ChevronDown size={14} aria-hidden />
                </button>
                <div
                  role="separator"
                  aria-orientation="vertical"
                  aria-label={t("workspace.resizeColumn", { name: meta.label })}
                  aria-valuenow={Math.round(c.getSize())}
                  aria-valuemin={COL_DRAG_MIN}
                  aria-valuemax={COL_DRAG_MAX}
                  tabIndex={0}
                  title={t("workspace.resizeColumnHint")}
                  data-testid={`resize-${c.id}`}
                  draggable={false}
                  onMouseDown={(e) => {
                    // the header is draggable (reorder): switch that off right away or the browser starts a drag instead of a resize
                    if (e.currentTarget.parentElement) e.currentTarget.parentElement.draggable = false;
                    header?.getResizeHandler()(e);
                  }}
                  onTouchStart={(e) => header?.getResizeHandler()(e)}
                  onClick={(e) => e.stopPropagation()}
                  onDoubleClick={(e) => {
                    e.stopPropagation();
                    autoFit(c.id);
                  }}
                  onKeyDown={(e) => onHandleKey(e, c)}
                  className={`group/rs absolute right-0 top-0 z-[3] flex h-full w-2 cursor-col-resize touch-none select-none justify-center outline-none`}
                >
                  <span className={`h-full w-px bg-zinc-300 group-hover/rs:w-0.5 group-hover/rs:bg-indigo-500 group-focus-visible/rs:w-0.5 group-focus-visible/rs:bg-indigo-500 dark:bg-zinc-600 ${sizingInfo.isResizingColumn === c.id ? "!w-0.5 !bg-indigo-500" : ""}`} />
                </div>
              </div>
            );
          })}
        </div>
        <div style={{ height: virt.getTotalSize(), position: "relative" }}>
          {virt.getVirtualItems().map((v) => {
            const item = items[v.index];
            if (!item) return null;
            const style = {
              position: "absolute" as const,
              top: 0,
              left: 0,
              width: "100%",
              height: v.size,
              transform: `translateY(${v.start}px)`,
            };
            if (item.kind === "group") {
              const isCollapsed = collapsed.has(item.albumId);
              const nSel = item.ids.filter((i) => selection.has(i)).length;
              const album = albumById.get(item.albumId);
              return (
                <div
                  key={`g${item.albumId}`}
                  style={style}
                  role="row" aria-rowindex={v.index + 2}
                  data-group-id={item.albumId}
                  data-testid="album-group"
                  className="flex items-center border-b border-zinc-200 bg-zinc-50 text-sm font-medium dark:border-zinc-800 dark:bg-zinc-900"
                >
                  {/* the label sticks to the left edge: scrolled horizontally the band never turns empty */}
                  <div role="rowheader" aria-colspan={leafCols.length + 1} className="sticky left-0 z-[1] flex h-full items-center gap-2 bg-zinc-50 px-2 pr-6 dark:bg-zinc-900">
                  <input
                    type="checkbox"
                    checked={nSel === item.ids.length && nSel > 0}
                    onChange={() => toggleGroup(item.ids)}
                    aria-label={t("tools.selectAlbumNamed", { name: item.name })}
                    data-testid="group-check"
                  />
                  <button
                    className="flex items-center gap-2 text-left"
                    aria-expanded={!isCollapsed}
                    aria-label={`${isCollapsed ? t("workspace.expandAlbum") : t("workspace.collapseAlbum")}: ${item.name}`}
                    data-testid="group-toggle"
                    onClick={() => {
                      const next = new Set(collapsed);
                      if (next.has(item.albumId)) next.delete(item.albumId);
                      else next.add(item.albumId);
                      setCollapsed(next);
                    }}
                  >
                    <span className="inline-block w-3 text-zinc-500 dark:text-zinc-400">{isCollapsed ? <ChevronRight size={14} aria-hidden /> : <ChevronDown size={14} aria-hidden />}</span>
                    {album && <Cover albumId={album.id} has={album.cover !== null} size={64} px={22} />}
                    <span>{item.name}</span>
                    {album?.artist && <span className="font-normal text-zinc-500 dark:text-zinc-400">· {album.artist}</span>}
                    <span className="text-xs font-normal text-zinc-500 dark:text-zinc-400">
                      · {t("count.track", { n: item.ids.length })}{nSel > 0 ? ` · ${t("count.selectedF", { n: nSel })}` : ""}
                    </span>
                  </button>
                  {album && <AlbumStatus album={album} density="cell" />}
                  </div>
                </div>
              );
            }
            const row = item.row;
            const trk = row.original;
            const sel = selection.has(trk.id);
            return (
              <div
                key={row.id}
                style={style}
                role="row" aria-rowindex={v.index + 2} aria-selected={sel}
                data-row-id={trk.id}
                data-selected={sel ? "1" : undefined}
                onContextMenu={(e) => {
                  e.preventDefault();
                  const cellEl = (e.target as HTMLElement).closest("[data-cell]");
                  const cellKey = cellEl?.getAttribute("data-cell");
                  if (cellKey) setActive({ id: trk.id, col: cellKey.slice(cellKey.indexOf(":") + 1) });
                  if (!selection.has(trk.id)) {
                    anchor.current = trk.id;
                    onSelectionChange(new Set([trk.id]));
                  }
                  setCtxMenu({ anchor: { x: e.clientX, y: e.clientY }, id: trk.id });
                }}
                className={`group flex select-none items-center border-b border-zinc-100 text-sm dark:border-zinc-800 ${
                  sel ? "bg-(--surface-selected)" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/50"
                }`}
              >
                <div
                  role="gridcell"
                  className={`sticky left-0 z-[1] flex h-full shrink-0 items-center justify-center ${stickyBg(sel)}`}
                  style={{ width: CHECK_W }}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (e.shiftKey && anchor.current !== null) selectRange(anchor.current, trk.id, selection);
                    else toggleOne(trk.id);
                  }}
                >
                  <input type="checkbox" checked={sel} onChange={() => undefined} aria-label={`${t("workspace.selectTrack")} ${trk.rel_path}`} />
                </div>
                {row.getVisibleCells().map((cell) => {
                  const meta = cell.column.columnDef.meta as ColMeta;
                  const colId = cell.column.id;
                  const isActive = active?.id === trk.id && active.col === colId;
                  const isEditing = editing?.pos.id === trk.id && editing.pos.col === colId;
                  const cellModified = meta.kind === "tag" && isModified(trk, meta.tagKey as string);
                  let content: React.ReactNode;
                  if (isEditing && editing) {
                    content = (
                      <CellEditor
                        initial={editing.seed}
                        onDone={(text, move) => finishEdit(editing.pos, text, move)}
                      />
                    );
                  } else if (meta.preview) {
                    const value = projectedOriginal(trk, meta.preview.base);
                    content = <span className="truncate text-indigo-700 dark:text-indigo-300" title={value}>{value}</span>;
                  } else if (meta.kind === "tag") content = <TagCell track={trk} tagKey={meta.tagKey as string} />;
                  else if (meta.kind === "cover") content = <CoverCell track={trk} mismatch={coverMismatch.has(trk.album_id)} />;
                  else if (meta.kind === "integrity") content = <IntegrityCell integrity={trk.integrity} />;
                  else if (meta.kind === "analysis")
                    content = (
                      <span className="flex min-w-0 flex-1 items-center gap-1">
                        <span className="min-w-0 flex-1 truncate">
                          <AnalysisCell analysis={trk.analysis} />
                        </span>
                        {onSpectrogram && (
                          <button
                            type="button"
                            className="shrink-0 rounded p-0.5 text-zinc-500 hover:bg-zinc-200 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-700 dark:hover:text-zinc-100"
                            title={t("shortcuts.openSpectrogram")}
                            aria-label={t("shortcuts.openSpectrogram")}
                            data-testid="cell-spectrogram"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSpectrogram(trk.id);
                            }}
                          >
                            <AudioLines size={14} />
                          </button>
                        )}
                      </span>
                    );
                  else {
                    const val = cellText(trk, colId);
                    const flag = meta.kind === "file" ? fileFlag(trk, columnVisibility) : null;
                    content = (
                      <span className="flex min-w-0 items-center gap-1">
                        {flag}
                        <span
                          className={`block min-w-0 truncate ${meta.kind === "album" ? "" : "font-mono text-xs text-zinc-500 dark:text-zinc-400"}`}
                          title={val}
                        >
                          {val}
                        </span>
                      </span>
                    );
                  }
                  if (colId === identityId && onPlay && !isEditing) {
                    content = (
                      <span className="flex min-w-0 flex-1 items-center gap-1">
                        <TrackPlayButton trackId={trk.id} onPlay={onPlay} />
                        <span className="min-w-0 flex-1 overflow-hidden">{content}</span>
                      </span>
                    );
                  }
                  return (
                    <div
                      key={cell.id}
                      role="gridcell" id={`cell-${trk.id}-${colId}`} aria-readonly={meta.kind !== "tag"}
                      data-cell={`${trk.id}:${colId}`}
                      data-active={isActive ? "1" : undefined}
                      style={{
                        width: cell.column.getSize(),
                        ...(colId === identityId ? { left: CHECK_W } : {}),
                        // "modified" = a 3 px indigo bar on the cell's left edge (inset: no layout shift)
                        ...(cellModified ? { boxShadow: colId === identityId ? MODIFIED_BAR_STICKY : MODIFIED_BAR } : {}),
                      }}
                      data-cell-modified={cellModified ? "1" : undefined}
                      className={`flex h-full shrink-0 items-center overflow-hidden px-2 ${
                        meta.kind === "tag" && !isEditing ? `group/cell cursor-text ${isActive ? "" : "hover:outline hover:outline-1 hover:-outline-offset-1 hover:outline-zinc-300 dark:hover:outline-zinc-600"} ` : ""
                      }${
                        colId === identityId ? `sm:sticky z-[1] ${stickyBg(sel)} ${STICKY_EDGE}` : ""
                      } ${
                        isActive ? "outline outline-2 -outline-offset-2 outline-(--modified)" : ""
                      } ${copied && copied.col === colId && copied.ids.has(trk.id) ? "copied-cell" : ""}`}
                      onMouseDown={(e) => {
                        // Keep WebKit's tab starting point on the grid, not the clicked cell.
                        if (e.button === 0 && !isEditing && !(e.target as Element).closest("button, a, input, textarea, select"))
                          e.preventDefault();
                      }}
                      onClick={(e) => cellClick(e, trk.id, colId)}
                      onDoubleClick={(e) => {
                        if (meta.kind === "tag") startEdit({ id: trk.id, col: colId }, undefined, e.currentTarget);
                        else if (meta.kind === "analysis" && onSpectrogram) onSpectrogram(trk.id);
                      }}
                    >
                      {content}
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
      {tracks.length === 0 && <div className="p-4"><EmptyState title={t("workspace.noTracks")}>{t("workspace.noTracksMatch")}</EmptyState></div>}

      {multi && (
        <MultiValueEditor
          anchor={multi.anchor}
          initial={multi.values}
          title={t("workspace.valuesOf", { name: metaById.get(multi.pos.col)?.label ?? "" })}
          onCancel={() => {
            setMulti(null);
            focusGrid();
          }}
          onSave={(values) => {
            const pos = multi.pos;
            setMulti(null);
            focusGrid();
            void commitValues(pos, values, multi.values);
          }}
        />
      )}

      {colMenu && menuMeta && (
        <Popover anchor={colMenu.anchor} onClose={() => setColMenu(null)} className="min-w-56 py-1" label={t("workspace.columnMenu")}>
          {(() => {
            const close = () => setColMenu(null);
            const id = colMenu.colId;
            const common = (
              <>
                <MenuSep />
                <MenuItem onClick={() => (moveColumn(id, -1), close())}>{t("workspace.moveLeft")}</MenuItem>
                <MenuItem onClick={() => (moveColumn(id, 1), close())}>{t("workspace.moveRight")}</MenuItem>
                <MenuItem onClick={() => (setHidden(id), close())}>{t("workspace.hideColumn")}</MenuItem>
              </>
            );
            const sort = (
              <>
                <MenuItem onClick={() => (setSorting([{ id, desc: false }]), close())}>{t("workspace.sortAZ")}</MenuItem>
                <MenuItem onClick={() => (setSorting([{ id, desc: true }]), close())}>{t("workspace.sortZA")}</MenuItem>
                {sortState(id) && <MenuItem onClick={() => (setSorting([]), close())}>{t("workspace.removeSorting")}</MenuItem>}
              </>
            );
            if (menuKey === undefined) {
              return (
                <>
                  {sort}
                  {common}
                </>
              );
            }
            return (
              <>
                {sort}
                <MenuSep />
                <MenuHeading>{t("workspace.removeTagKey", { key: menuKey })}</MenuHeading>
                <MenuItem onClick={() => (clearColumn(menuKey, "all"), close())}>{t("workspace.allRowsN", { n: visibleIds.length })}</MenuItem>
                <MenuItem disabled={selectedOrdered.length === 0} onClick={() => (clearColumn(menuKey, "selected"), close())}>
                  {t("workspace.onlySelectedN", { n: selectedOrdered.length })}
                </MenuItem>
                <MenuSep />
                <MenuItem onClick={() => (close(), onColumnAction("rename_tag", menuKey))}>{t("workspace.renameTag")}</MenuItem>
                <MenuItem onClick={() => (close(), onColumnAction("set_value", menuKey))}>{t("workspace.setValue")}</MenuItem>
                <MenuItem onClick={() => (close(), onColumnAction("case", menuKey))}>{t("workspace.changeCase")}</MenuItem>
                <MenuItem onClick={() => (close(), onColumnAction("find_replace", menuKey))}>{t("workspace.findAndReplace")}</MenuItem>
                {common}
              </>
            );
          })()}
        </Popover>
      )}

      {ctxMenu && (
        <Popover anchor={ctxMenu.anchor} onClose={() => setCtxMenu(null)} className="min-w-56 py-1" label={t("workspace.rowMenu")}>
          <MenuItem
            onClick={() => {
              setCtxMenu(null);
              void actions.restore(ctxIds);
            }}
          >
            {t("workspace.revertToOriginalN", { n: ctxIds.length })}
          </MenuItem>
          <MenuItem
            onClick={() => {
              setCtxMenu(null);
              onRowAction("move");
            }}
          >
            {t("workspace.moveToAnother")}
          </MenuItem>
          {active && isEditable(active.col) && (
            <MenuItem
              onClick={() => {
                setCtxMenu(null);
                const t = rowById.get(ctxMenu.id);
                const meta = metaById.get(active.col);
                if (t && meta?.tagKey) {
                  const el = scrollRef.current?.querySelector(`[data-cell="${ctxMenu.id}:${CSS.escape(active.col)}"]`);
                  setMulti({
                    pos: { id: ctxMenu.id, col: active.col },
                    anchor: el ? anchorOf(el) : ctxMenu.anchor,
                    values: lookup(t.tags, meta.tagKey) ?? [],
                  });
                }
              }}
            >
              {t("workspace.editMultipleValues")}
            </MenuItem>
          )}
          {onSpectrogram && (
            <MenuItem
              onClick={() => {
                const id = ctxMenu.id;
                setCtxMenu(null);
                onSpectrogram(id);
              }}
            >
              {t("workspace.spectrogram2")}
            </MenuItem>
          )}
          <MenuSep />
          <MenuItem hint={/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘C" : "Ctrl+C"} disabled={!active} onClick={() => (setCtxMenu(null), void menuCopy())}>
            {t("workspace.copy")}
          </MenuItem>
          <MenuItem hint={/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘V" : "Ctrl+V"} disabled={!active || !isCellEditable(active.col)} onClick={() => (setCtxMenu(null), void menuPaste())}>
            {t("workspace.paste")}
          </MenuItem>
          <MenuItem onClick={() => (setCtxMenu(null), void copyRows())}>{t("workspace.copyRowsTsv")}</MenuItem>
        </Popover>
      )}
    </div>
  );
}
