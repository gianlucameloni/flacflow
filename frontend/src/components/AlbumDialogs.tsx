import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { albumTitle } from "../lib";

function Modal({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      className="m-auto w-full max-w-lg rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
    >
      {open && (
        <div className="space-y-3 p-5">
          <h2 className="text-lg font-semibold">{title}</h2>
          {children}
        </div>
      )}
    </dialog>
  );
}

function label(a: AlbumSummary) {
  return `${albumTitle(a)}${a.artist ? ` — ${a.artist}` : ""} (${a.track_count})`;
}

/** Move the given tracks to another existing album, or to a new one. */
export function MoveDialog({
  trackIds,
  open,
  actions,
  onClose,
  onDone,
}: {
  trackIds: number[];
  open: boolean;
  actions: TrackActions;
  onClose: () => void;
  onDone?: (albumId: number | undefined) => void;
}) {
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: open });
  const [target, setTarget] = useState<string>("new");
  const list = albums.data ?? [];
  return (
    <Modal open={open} title={`Sposta ${trackIds.length} ${trackIds.length === 1 ? "traccia" : "tracce"}`} onClose={onClose}>
      <label className="block space-y-1 text-sm">
        <span className="text-xs font-medium uppercase tracking-wide text-zinc-500">Album di destinazione</span>
        <select
          className="w-full rounded border border-zinc-300 bg-white px-2 py-1.5 dark:border-zinc-700 dark:bg-zinc-950"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          aria-label="Album di destinazione"
        >
          <option value="new">+ Nuovo album</option>
          {list.map((a) => (
            <option key={a.id} value={a.id}>
              {label(a)}
            </option>
          ))}
        </select>
      </label>
      <p className="text-xs text-zinc-500">
        I tag non vengono modificati; il provider è quello dell'album di destinazione. Annullabile con ⌘Z.
      </p>
      <div className="flex justify-end gap-2">
        <button className="btn" onClick={onClose}>
          Annulla
        </button>
        <button
          className="btn btn-primary"
          onClick={async () => {
            const res = await actions.move(trackIds, target === "new" ? null : Number(target));
            if (res) {
              onClose();
              onDone?.(res.album_id);
            }
          }}
        >
          Sposta
        </button>
      </div>
    </Modal>
  );
}

/** Merge several albums into one target. */
export function MergeDialog({
  open,
  initialIds,
  actions,
  onClose,
  onDone,
}: {
  open: boolean;
  initialIds: number[];
  actions: TrackActions;
  onClose: () => void;
  onDone?: (albumId: number | undefined) => void;
}) {
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: open });
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [target, setTarget] = useState<number | null>(null);
  useEffect(() => {
    if (open) {
      setPicked(new Set(initialIds));
      setTarget(initialIds[0] ?? null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const list = albums.data ?? [];
  const chosen = list.filter((a) => picked.has(a.id));
  const valid = chosen.length >= 2 && target !== null && picked.has(target);
  return (
    <Modal open={open} title="Unisci album" onClose={onClose}>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">
        Scegli gli album da unire e quello di destinazione (●): ne mantiene provider e impostazioni.
      </p>
      <ul className="max-h-72 space-y-1 overflow-auto text-sm" data-testid="merge-list">
        {list.map((a) => (
          <li key={a.id} className="flex items-center gap-2">
            <input
              type="checkbox"
              aria-label={`Includi ${albumTitle(a)}`}
              checked={picked.has(a.id)}
              onChange={(e) => {
                const next = new Set(picked);
                if (e.target.checked) next.add(a.id);
                else next.delete(a.id);
                setPicked(next);
                if (target === a.id && !e.target.checked) setTarget([...next][0] ?? null);
                if (target === null && e.target.checked) setTarget(a.id);
              }}
            />
            <input
              type="radio"
              name="merge-target"
              aria-label={`Destinazione ${albumTitle(a)}`}
              disabled={!picked.has(a.id)}
              checked={target === a.id}
              onChange={() => setTarget(a.id)}
            />
            <span className="truncate">{label(a)}</span>
          </li>
        ))}
      </ul>
      <div className="flex justify-end gap-2">
        <button className="btn" onClick={onClose}>
          Annulla
        </button>
        <button
          className="btn btn-primary"
          disabled={!valid}
          onClick={async () => {
            const res = await actions.merge([...picked], target as number);
            if (res) {
              onClose();
              onDone?.(res.album_id);
            }
          }}
        >
          Unisci {chosen.length > 1 ? `${chosen.length} album` : ""}
        </button>
      </div>
    </Modal>
  );
}
