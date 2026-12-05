import { type ColumnDef, flexRender, getCoreRowModel, type Row, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { type MouseEvent, useMemo, useRef, useState } from "react";
import type { TrackRow } from "../api/types";

/**
 * Shared, virtualized track grid (album view and all-tracks view).
 *
 * Read-only for now (Phase 3 makes it editable). Editing hooks are planned through the column
 * `meta` (`tagKey`, `editable`), the controlled `selection`, and the per-cell `TagCell`.
 */

export interface GridColMeta {
  tagKey?: string;
  editable?: boolean;
}

export interface TrackGridProps {
  tracks: TrackRow[];
  mode: "album" | "all";
  groupByAlbum?: boolean;
  selection: ReadonlySet<number>;
  onSelectionChange: (next: Set<number>) => void;
}

const FIXED_TAGS = ["DISCNUMBER", "TRACKNUMBER", "TITLE", "ARTIST"];
const PREFERRED = ["ALBUMARTIST", "ALBUM", "DATE"];
const ROW_H = 32;
const GROUP_H = 34;

export function lookup(tags: Record<string, string[]>, key: string): string[] | undefined {
  const f = key.toUpperCase();
  for (const [k, v] of Object.entries(tags)) if (k.toUpperCase() === f) return v;
  return undefined;
}

/** Union of tag keys across tracks, case-insensitive (first spelling seen wins). */
export function unionKeys(tracks: TrackRow[]): string[] {
  const seen = new Map<string, string>();
  for (const t of tracks) {
    for (const k of Object.keys(t.tags)) {
      const f = k.toUpperCase();
      if (!seen.has(f)) seen.set(f, k);
    }
  }
  const folded = [...seen.keys()].filter((f) => !FIXED_TAGS.includes(f));
  const first = PREFERRED.filter((p) => seen.has(p));
  const rest = folded.filter((f) => !PREFERRED.includes(f)).sort();
  return [...first, ...rest].map((f) => seen.get(f) as string);
}

function isModified(t: TrackRow, key: string): boolean {
  const f = key.toUpperCase();
  return t.modified_keys.some((m) => m.toUpperCase() === f);
}

/** A tag cell: highlighted when different from the original, tooltip = original value. */
export function TagCell({ track, tagKey }: { track: TrackRow; tagKey: string }) {
  const val = lookup(track.tags, tagKey)?.join(" ; ") ?? "";
  const modified = isModified(track, tagKey);
  const orig = lookup(track.original_tags, tagKey)?.join(" ; ");
  return (
    <span
      title={modified ? `Originale: ${orig ?? "(assente)"}` : undefined}
      className={`block truncate ${modified ? "rounded bg-indigo-100 px-1 dark:bg-indigo-900/50" : ""}`}
    >
      {val || (modified ? <span className="italic text-zinc-400">(vuoto)</span> : "")}
    </span>
  );
}

function widthFor(key: string): number {
  const k = key.toUpperCase();
  if (k === "TITLE") return 260;
  if (k === "ARTIST" || k === "ALBUMARTIST" || k === "ALBUM") return 190;
  if (k === "DISCNUMBER" || k === "TRACKNUMBER") return 70;
  if (k === "COMMENT") return 220;
  return 140;
}

export function buildColumns(tracks: TrackRow[], mode: "album" | "all"): ColumnDef<TrackRow>[] {
  const cols: ColumnDef<TrackRow>[] = [];
  const meta = (m: GridColMeta) => m as unknown as ColumnDef<TrackRow>["meta"];
  if (mode === "all") {
    cols.push({
      id: "_album",
      header: "Album",
      size: 200,
      accessorFn: (t) => t.album_name ?? "",
      cell: (c) => <span className="block truncate">{c.getValue<string>()}</span>,
    });
    cols.push({
      id: "_path",
      header: "Percorso",
      size: 320,
      accessorFn: (t) => t.rel_path,
      cell: (c) => (
        <span className="block truncate font-mono text-xs text-zinc-500" title={c.getValue<string>()}>
          {c.getValue<string>()}
        </span>
      ),
    });
  } else {
    cols.push({
      id: "_file",
      header: "File",
      size: 260,
      accessorFn: (t) => t.filename,
      cell: (c) => (
        <span className="block truncate font-mono text-xs text-zinc-500" title={c.getValue<string>()}>
          {c.getValue<string>()}
        </span>
      ),
    });
  }
  cols.push({
    id: "_disc",
    header: "Disco",
    size: 70,
    accessorFn: (t) => t.disc,
    meta: meta({ tagKey: "DISCNUMBER", editable: true }),
    cell: (c) => {
      const t = c.row.original;
      if (t.suggested_disc !== null)
        return (
          <span className="text-amber-700 dark:text-amber-400" title={`Proposto dalla cartella "${t.disc_folder}"`}>
            {t.suggested_disc}*
          </span>
        );
      const modified = isModified(t, "DISCNUMBER");
      const orig = lookup(t.original_tags, "DISCNUMBER")?.join(" ; ");
      return (
        <span
          title={modified ? `Originale: ${orig ?? "(assente)"}` : undefined}
          className={modified ? "rounded bg-indigo-100 px-1 dark:bg-indigo-900/50" : "text-zinc-500"}
        >
          {t.disc ?? "—"}
        </span>
      );
    },
  });
  const tagCol = (key: string, header: string): ColumnDef<TrackRow> => ({
    id: `tag:${key.toUpperCase()}`,
    header,
    size: widthFor(key),
    accessorFn: (t) => lookup(t.tags, key)?.join(" ; ") ?? "",
    meta: meta({ tagKey: key, editable: true }),
    cell: (c) => <TagCell track={c.row.original} tagKey={key} />,
  });
  cols.push(tagCol("TRACKNUMBER", "Traccia"));
  cols.push(tagCol("TITLE", "Titolo"));
  cols.push(tagCol("ARTIST", "Artista"));
  for (const key of unionKeys(tracks)) cols.push(tagCol(key, key));
  return cols;
}

type Item =
  | { kind: "group"; albumId: number; name: string; ids: number[] }
  | { kind: "row"; row: Row<TrackRow> };

export function TrackGrid({ tracks, mode, groupByAlbum, selection, onSelectionChange }: TrackGridProps) {
  const columns = useMemo(() => buildColumns(tracks, mode), [tracks, mode]);
  const table = useReactTable({
    data: tracks,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getRowId: (t) => String(t.id),
  });
  const rows = table.getRowModel().rows;
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const anchor = useRef<number | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  const grouped = mode === "all" && !!groupByAlbum;
  const items = useMemo<Item[]>(() => {
    if (!grouped) return rows.map((row) => ({ kind: "row", row }));
    const out: Item[] = [];
    let current: Extract<Item, { kind: "group" }> | null = null;
    for (const row of rows) {
      const t = row.original;
      if (!current || current.albumId !== t.album_id) {
        current = { kind: "group", albumId: t.album_id, name: t.album_name ?? t.album_folder ?? "", ids: [] };
        out.push(current);
      }
      current.ids.push(t.id);
      if (!collapsed.has(t.album_id)) out.push({ kind: "row", row });
    }
    return out;
  }, [rows, grouped, collapsed]);

  const visibleIds = useMemo(
    () => items.flatMap((i) => (i.kind === "row" ? [i.row.original.id] : [])),
    [items],
  );

  const virt = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => (items[i]?.kind === "group" ? GROUP_H : ROW_H),
    overscan: 14,
  });

  const totalWidth = 36 + table.getVisibleLeafColumns().reduce((n, c) => n + c.getSize(), 0);
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selection.has(id));

  const toggleAll = () => onSelectionChange(allSelected ? new Set() : new Set(visibleIds));

  const clickRow = (e: MouseEvent, id: number) => {
    const additive = e.metaKey || e.ctrlKey;
    if (e.shiftKey && anchor.current !== null) {
      const a = visibleIds.indexOf(anchor.current);
      const b = visibleIds.indexOf(id);
      if (a >= 0 && b >= 0) {
        const range = visibleIds.slice(Math.min(a, b), Math.max(a, b) + 1);
        onSelectionChange(new Set(additive ? [...selection, ...range] : range));
        return;
      }
    }
    anchor.current = id;
    if (additive) {
      const next = new Set(selection);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      onSelectionChange(next);
    } else {
      onSelectionChange(new Set([id]));
    }
  };

  const toggleOne = (id: number) => {
    const next = new Set(selection);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    anchor.current = id;
    onSelectionChange(next);
  };

  const toggleGroup = (ids: number[]) => {
    const all = ids.every((i) => selection.has(i));
    const next = new Set(selection);
    for (const i of ids) {
      if (all) next.delete(i);
      else next.add(i);
    }
    onSelectionChange(next);
  };

  return (
    <div ref={scrollRef} className="card max-h-[68vh] min-h-[200px] overflow-auto" data-testid="track-grid">
      <div style={{ width: totalWidth, minWidth: "100%" }}>
        <div className="sticky top-0 z-10 flex border-b border-zinc-200 bg-zinc-100 text-xs uppercase tracking-wide text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400">
          <div className="flex w-9 shrink-0 items-center justify-center py-2">
            <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Seleziona tutte" />
          </div>
          {table.getHeaderGroups()[0]?.headers.map((h) => (
            <div key={h.id} style={{ width: h.getSize() }} className="shrink-0 truncate px-3 py-2 font-medium">
              {flexRender(h.column.columnDef.header, h.getContext())}
            </div>
          ))}
        </div>
        <div style={{ height: virt.getTotalSize(), position: "relative" }}>
          {virt.getVirtualItems().map((v) => {
            const item = items[v.index];
            if (!item) return null;
            const style = { position: "absolute" as const, top: 0, left: 0, width: "100%", height: v.size, transform: `translateY(${v.start}px)` };
            if (item.kind === "group") {
              const isCollapsed = collapsed.has(item.albumId);
              const nSel = item.ids.filter((i) => selection.has(i)).length;
              return (
                <div
                  key={`g${item.albumId}`}
                  style={style}
                  className="flex items-center gap-2 border-b border-zinc-200 bg-zinc-50 px-2 text-sm font-medium dark:border-zinc-800 dark:bg-zinc-900"
                >
                  <input
                    type="checkbox"
                    checked={nSel === item.ids.length && nSel > 0}
                    onChange={() => toggleGroup(item.ids)}
                    aria-label="Seleziona album"
                  />
                  <button
                    className="flex items-center gap-2 text-left"
                    onClick={() => {
                      const next = new Set(collapsed);
                      if (next.has(item.albumId)) next.delete(item.albumId);
                      else next.add(item.albumId);
                      setCollapsed(next);
                    }}
                  >
                    <span className="inline-block w-3 text-zinc-500">{isCollapsed ? "▸" : "▾"}</span>
                    <span>{item.name}</span>
                    <span className="text-xs font-normal text-zinc-500">
                      {item.ids.length} tracce{nSel > 0 ? ` · ${nSel} selezionate` : ""}
                    </span>
                  </button>
                </div>
              );
            }
            const row = item.row;
            const sel = selection.has(row.original.id);
            return (
              <div
                key={row.id}
                style={style}
                onClick={(e) => clickRow(e, row.original.id)}
                className={`flex cursor-default select-none items-center border-b border-zinc-100 text-sm dark:border-zinc-800 ${
                  sel ? "bg-indigo-50 dark:bg-indigo-950/40" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/50"
                }`}
              >
                <div
                  className="flex w-9 shrink-0 items-center justify-center"
                  onClick={(e) => {
                    e.stopPropagation();
                    if (e.shiftKey) clickRow(e, row.original.id);
                    else toggleOne(row.original.id);
                  }}
                >
                  <input type="checkbox" checked={sel} onChange={() => undefined} aria-label="Seleziona traccia" />
                </div>
                {row.getVisibleCells().map((cell) => (
                  <div key={cell.id} style={{ width: cell.column.getSize() }} className="shrink-0 overflow-hidden px-3">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
      {tracks.length === 0 && <p className="p-6 text-center text-sm text-zinc-500">Nessuna traccia.</p>}
    </div>
  );
}
