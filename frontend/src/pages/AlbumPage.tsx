import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  type ColumnDef,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { useMemo } from "react";
import { api } from "../api/client";
import type { TrackView } from "../api/types";
import { Cover } from "../components/Cover";
import { WARNING_LABELS, albumTitle, formatDuration } from "../lib";

const PREFERRED = ["DISCNUMBER", "TRACKNUMBER", "TITLE", "ARTIST", "ALBUMARTIST", "ALBUM", "DATE"];

/** Union of tag keys across tracks, case-insensitive (first spelling seen wins). */
function unionKeys(tracks: TrackView[]): string[] {
  const seen = new Map<string, string>();
  for (const t of tracks) {
    for (const k of Object.keys(t.tags)) {
      const f = k.toUpperCase();
      if (!seen.has(f)) seen.set(f, k);
    }
  }
  const folded = [...seen.keys()];
  const first = PREFERRED.filter((p) => seen.has(p));
  const rest = folded.filter((f) => !PREFERRED.includes(f)).sort();
  return [...first, ...rest].map((f) => seen.get(f) as string);
}

function lookup(tags: Record<string, string[]>, key: string): string[] | undefined {
  const f = key.toUpperCase();
  for (const [k, v] of Object.entries(tags)) if (k.toUpperCase() === f) return v;
  return undefined;
}

export function AlbumPage({ albumId }: { albumId: number }) {
  const q = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const tracks = q.data?.tracks;

  const columns = useMemo<ColumnDef<TrackView>[]>(() => {
    const keys = tracks ? unionKeys(tracks) : [];
    const cols: ColumnDef<TrackView>[] = [
      {
        id: "_file",
        header: "File",
        accessorFn: (t) => t.filename,
        cell: (c) => <span className="font-mono text-xs text-zinc-500">{c.getValue<string>()}</span>,
      },
      {
        id: "_disc",
        header: "Disco",
        accessorFn: (t) => t.disc,
        cell: (c) => {
          const t = c.row.original;
          if (t.suggested_disc !== null)
            return (
              <span className="text-amber-700 dark:text-amber-400" title={`Proposto dalla cartella "${t.disc_folder}"`}>
                {t.suggested_disc}*
              </span>
            );
          return <span className="text-zinc-500">{t.disc ?? "—"}</span>;
        },
      },
    ];
    for (const key of keys) {
      cols.push({
        id: `tag:${key}`,
        header: key,
        accessorFn: (t) => lookup(t.tags, key)?.join(" ; ") ?? "",
        cell: (c) => {
          const t = c.row.original;
          const modified = t.modified_keys.some((m) => m.toUpperCase() === key.toUpperCase());
          const orig = lookup(t.original_tags, key)?.join(" ; ");
          const val = c.getValue<string>();
          return (
            <span
              title={modified ? `Originale: ${orig ?? "(assente)"}` : undefined}
              className={modified ? "rounded bg-indigo-100 px-1 dark:bg-indigo-900/50" : ""}
            >
              {val}
            </span>
          );
        },
      });
    }
    return cols;
  }, [tracks]);

  const table = useReactTable({ data: tracks ?? [], columns, getCoreRowModel: getCoreRowModel() });

  if (q.isLoading) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  if (q.error) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-red-600">{q.error.message}</p>
        <Link to="/" className="btn">
          ← Workspace
        </Link>
      </div>
    );
  }
  const album = q.data!.album;
  const first = tracks?.[0];

  return (
    <div className="space-y-4">
      <Link to="/" className="text-sm text-indigo-700 hover:underline dark:text-indigo-300">
        ← Torna agli album
      </Link>
      <div className="card flex flex-wrap items-center gap-4 p-4">
        <Cover albumId={album.id} has={album.cover !== null} size={256} px={96} />
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-xl font-semibold">{albumTitle(album)}</h1>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {album.artist ?? "Artista sconosciuto"}
            {album.year ? ` · ${album.year}` : ""} · {album.track_count} tracce
            {album.disc_count > 1 ? ` · ${album.disc_count} dischi` : ""} · {album.format} · {formatDuration(album.duration)}
          </p>
          <p className="mt-1 font-mono text-xs text-zinc-500">{album.folder_rel}</p>
          <div className="mt-2 flex flex-wrap gap-1">
            {album.warnings.map((w) => (
              <span key={w} className="badge">
                {WARNING_LABELS[w] ?? w}
              </span>
            ))}
          </div>
          {first && first.pictures[0] && (
            <p className="mt-1 text-xs text-zinc-500">
              Copertina incorporata: {first.pictures[0].width}×{first.pictures[0].height} · {first.pictures[0].mime} ·{" "}
              {Math.round(first.pictures[0].size / 1024)} KB
            </p>
          )}
        </div>
        <p className="text-xs text-zinc-500">Vista provvisoria in sola lettura — la tag grid arriva nella fase 3.</p>
      </div>

      <div className="card overflow-auto">
        <table className="min-w-full text-left text-sm">
          <thead className="sticky top-0 bg-zinc-100 text-xs uppercase tracking-wide text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => (
                  <th key={h.id} className="whitespace-nowrap px-3 py-2 font-medium">
                    {flexRender(h.column.columnDef.header, h.getContext())}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => (
              <tr key={row.id} className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50">
                {row.getVisibleCells().map((cell) => (
                  <td key={cell.id} className="max-w-[28rem] truncate whitespace-nowrap px-3 py-1.5">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
