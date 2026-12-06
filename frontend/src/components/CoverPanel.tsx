import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Folder, Star, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { PictureInfo, TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { formatBytes, pictureTypeName } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { plural } from "../lib";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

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

  const qc = useQueryClient();
  const removeCovers = async (action: "remove" | "remove_all", hash?: string) => {
    const n = wholeAlbum ? new Set(selected.map((t) => t.album_id)).size : ids.length;
    const ok = await actions.pictures({ track_ids: ids, action, hash, whole_album: wholeAlbum });
    if (ok)
      toastUndoable(
        qc,
        wholeAlbum
          ? `Copertine rimosse da ${plural(n, "album", "album")}`
          : `Copertine rimosse da ${plural(ids.length, "traccia", "tracce")}`,
      );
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
            <div className="text-zinc-500 dark:text-zinc-400">
              {g.pic.width}×{g.pic.height} · {formatBytes(g.pic.size)} · {g.pic.mime}
            </div>
            <div className="text-zinc-500 dark:text-zinc-400">
              su {g.ids.length}/{selected.length} tracce
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              <Button
                size="sm"
                icon={Check}
                onClick={() => void applyHash(g.pic.hash)}
                title={wholeAlbum ? "Imposta come copertina di tutte le tracce degli album selezionati" : "Imposta come copertina delle tracce selezionate"}
              >
                Usa come copertina
              </Button>
              <Button size="sm" variant="danger-ghost" icon={Trash2} onClick={() => void removeCovers("remove", g.pic.hash)}>
                Rimuovi
              </Button>
            </div>
          </div>
        </div>
      ))}
      {without > 0 && (
        <p className="flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400">
          <AlertTriangle size={12} aria-hidden />
          {without === selected.length ? "Nessuna copertina" : `${plural(without, "traccia senza copertina", "tracce senza copertina")}`}
        </p>
      )}
      <label className="flex items-center gap-1.5 text-xs">
        <input type="checkbox" checked={wholeAlbum} onChange={(e) => setWholeAlbum(e.target.checked)} />
        Ambito: tutto l'album
      </label>
      <div className="flex flex-wrap gap-1">
        <Button size="sm" icon={Upload} onClick={() => fileRef.current?.click()}>
          Carica…
        </Button>
        <Button size="sm" icon={Folder} onClick={() => setFolder(true)}>
          Scegli da cartella…
        </Button>
        <Button size="sm" variant="danger-ghost" icon={Trash2} disabled={groups.size === 0} onClick={() => void removeCovers("remove_all")}>
          Rimuovi tutte
        </Button>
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
      <p className="text-xs text-zinc-500 dark:text-zinc-400">Trascina qui un'immagine JPEG/PNG per usarla come copertina.</p>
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
    <Dialog open onClose={onClose} title="Immagini nella cartella sorgente" size="md" footer={<Button onClick={onClose}>Chiudi</Button>}>
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> Caricamento…
        </p>
      )}
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      {q.data && q.data.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessuna immagine JPEG/PNG trovata.</p>}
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
            <div className="flex items-center gap-1 truncate font-medium">
              <span className="truncate">{img.name}</span>
              {img.preferred && <Star size={12} aria-label="Immagine consigliata" className="shrink-0 fill-current text-indigo-600 dark:text-indigo-400" />}
            </div>
            <div className="text-zinc-500 dark:text-zinc-400">
              {img.width}×{img.height} · {formatBytes(img.size)}
            </div>
            <div className="truncate text-zinc-500 dark:text-zinc-400">{img.folder}</div>
          </button>
        ))}
      </div>
    </Dialog>
  );
}
