import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { PictureInfo, TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { formatBytes, pictureTypeName } from "../grid/tags";
import { toast } from "./Toast";

interface Group {
  pic: PictureInfo;
  ids: number[];
}

/** Cover panel of the selection: thumbnails + metadata, upload / folder image / remove / album-wide. */
export function CoverPanel({ selected, actions }: { selected: TrackRow[]; actions: TrackActions }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [wholeAlbum, setWholeAlbum] = useState(false);
  const [drag, setDrag] = useState(false);
  const [folder, setFolder] = useState(false);
  const ids = selected.map((t) => t.id);
  const groups = new Map<string, Group>();
  let without = 0;
  for (const t of selected) {
    if (t.pictures.length === 0) without++;
    for (const p of t.pictures) {
      const k = `${p.hash}:${p.type}`;
      const g = groups.get(k) ?? { pic: p, ids: [] };
      g.ids.push(t.id);
      groups.set(k, g);
    }
  }
  const firstAlbum = selected[0]?.album_id;

  const applyHash = (hash: string, whole = wholeAlbum) =>
    actions.pictures({ track_ids: ids, action: "set_front", hash, whole_album: whole });

  const upload = async (file: File) => {
    try {
      const pic = await api.uploadPicture(file);
      await applyHash(pic.hash);
    } catch (e) {
      toast(e instanceof ApiError || e instanceof Error ? e.message : String(e), "error");
    }
  };

  return (
    <div
      className={`space-y-2 rounded-md ${drag ? "ring-2 ring-indigo-400 ring-offset-2" : ""}`}
      data-testid="cover-panel"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDrag(true);
        }
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        const f = e.dataTransfer.files[0];
        if (f) void upload(f);
      }}
    >
      {[...groups.values()].map((g) => (
        <div key={`${g.pic.hash}:${g.pic.type}`} className="flex gap-2" data-testid="cover-item">
          <img
            src={api.pictureUrl(g.pic.hash, 128)}
            alt=""
            className="h-16 w-16 shrink-0 rounded object-cover"
          />
          <div className="min-w-0 flex-1 text-xs">
            <div className="font-medium">{pictureTypeName(g.pic.type)}</div>
            <div className="text-zinc-500">
              {g.pic.width}×{g.pic.height} · {formatBytes(g.pic.size)} · {g.pic.mime}
            </div>
            <div className="text-zinc-500">
              su {g.ids.length}/{selected.length} tracce
            </div>
            <div className="mt-1 flex flex-wrap gap-2">
              <button
                className="text-indigo-600 hover:underline"
                onClick={() => void applyHash(g.pic.hash, true)}
                title="Imposta come copertina di tutte le tracce degli album selezionati"
              >
                Applica a tutto l'album
              </button>
              <button
                className="text-red-600 hover:underline"
                onClick={() => void actions.pictures({ track_ids: ids, action: "remove", hash: g.pic.hash })}
              >
                Rimuovi
              </button>
            </div>
          </div>
        </div>
      ))}
      {without > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-400">
          {without === selected.length ? "Nessuna copertina" : `${without} tracce senza copertina`}
        </p>
      )}
      <label className="flex items-center gap-1.5 text-xs">
        <input type="checkbox" checked={wholeAlbum} onChange={(e) => setWholeAlbum(e.target.checked)} />
        Applica a tutto l'album
      </label>
      <div className="flex flex-wrap gap-2">
        <button className="btn !px-2 !py-1 text-xs" onClick={() => fileRef.current?.click()}>
          Carica…
        </button>
        <button className="btn !px-2 !py-1 text-xs" onClick={() => setFolder(true)}>
          Scegli da cartella…
        </button>
        <button
          className="btn !px-2 !py-1 text-xs"
          disabled={groups.size === 0}
          onClick={() => void actions.pictures({ track_ids: ids, action: "remove_all" })}
        >
          Rimuovi tutte
        </button>
      </div>
      <input
        ref={fileRef}
        type="file"
        accept="image/jpeg,image/png"
        className="hidden"
        data-testid="cover-file-input"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void upload(f);
        }}
      />
      <p className="text-xs text-zinc-400">Trascina qui un'immagine JPEG/PNG per usarla come copertina.</p>
      {folder && firstAlbum !== undefined && (
        <FolderImages
          albumId={firstAlbum}
          onClose={() => setFolder(false)}
          onPick={async (path) => {
            setFolder(false);
            try {
              const pic = await api.importPicture(path);
              await applyHash(pic.hash);
            } catch (e) {
              toast(e instanceof Error ? e.message : String(e), "error");
            }
          }}
        />
      )}
    </div>
  );
}

function FolderImages({
  albumId,
  onClose,
  onPick,
}: {
  albumId: number;
  onClose: () => void;
  onPick: (path: string) => void;
}) {
  const q = useQuery({ queryKey: ["album-images", albumId], queryFn: () => api.albumImages(albumId) });
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4" onMouseDown={onClose}>
      <div
        className="card max-h-[80vh] w-full max-w-xl overflow-auto p-4"
        role="dialog"
        aria-label="Immagini nella cartella"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-semibold">Immagini nella cartella sorgente</h2>
          <button className="btn" onClick={onClose}>
            Chiudi
          </button>
        </div>
        {q.isLoading && <p className="text-sm text-zinc-500">Caricamento…</p>}
        {q.error && <p className="text-sm text-red-600">{q.error.message}</p>}
        {q.data && q.data.length === 0 && <p className="text-sm text-zinc-500">Nessuna immagine JPEG/PNG trovata.</p>}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {(q.data ?? []).map((img) => (
            <button
              key={img.path}
              className="rounded-md border border-zinc-200 p-2 text-left text-xs hover:border-indigo-500 dark:border-zinc-700"
              onClick={() => onPick(img.path)}
              data-testid="folder-image"
              title={img.path}
            >
              <img src={api.sourceImageUrl(img.path, 256)} alt="" className="mb-1 aspect-square w-full rounded object-cover" />
              <div className="truncate font-medium">
                {img.name} {img.preferred && <span className="text-indigo-600">★</span>}
              </div>
              <div className="text-zinc-500">
                {img.width}×{img.height} · {formatBytes(img.size)}
              </div>
              <div className="truncate text-zinc-400">{img.folder}</div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
