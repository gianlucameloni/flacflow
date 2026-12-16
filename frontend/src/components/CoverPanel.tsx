import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Crop, Folder, ImageUp, Star, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import { useDecodedPictures, useSourceImage } from "./useArtwork";
import type { FolderImage, PictureInfo, TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { formatBytes, pictureTypeName } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { useReview } from "./FindingAction";
import { CropDialog } from "./CropDialog";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { useT } from "../i18n";

interface Group {
  pic: PictureInfo;
  ids: number[];
}

/** Cover panel of the selection: thumbnails + metadata, upload / folder image / remove / album-wide. */
/** «Find a better cover…»: opens the cover review panel of the album (DESIGN 18.2, 18.9). */
function CoverSearchButton({ albumId }: { albumId: number }) {
  const t = useT();
  const review = useReview(albumId);
  return (
    <Button size="sm" icon={ImageUp} onClick={() => review("cover")} title={t("coverSearch.buttonHint")} data-testid="cover-search-open">
      {t("coverSearch.button")}
    </Button>
  );
}

export function CoverPanel({ selected, actions, albumTracks }: { albumTracks?: TrackRow[]; selected: TrackRow[]; actions: TrackActions }) {
  const t = useT();
  const fileRef = useRef<HTMLInputElement>(null);
  const [wholeAlbum, setWholeAlbum] = useState(false);
  const [drag, setDrag] = useState(false);
  const [folder, setFolder] = useState(false);
  const [crop, setCrop] = useState<Group | null>(null);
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
  const decoded = useDecodedPictures([...groups.values()].map((g) => g.pic.hash));
  const firstAlbum = selected[0]?.album_id;
  const albumSize = albumTracks?.length;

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
    const result = await actions.pictures({ track_ids: ids, action, hash, whole_album: wholeAlbum });
    if (result)
      toastUndoable(
        qc,
        result,
        wholeAlbum
          ? t("workspace.coversRemovedFromAlbums", { n })
          : t("workspace.coversRemovedFromTracks", { n: ids.length }),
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
            src={decoded(g.pic.hash)?.data}
            alt=""
            className="h-16 w-16 shrink-0 rounded object-cover"
          />
          <div className="min-w-0 flex-1 text-xs">
            {decoded(g.pic.hash)?.error && <span>{t("coverSearch.imageUnavailable")}</span>}
            <div className="font-medium">{pictureTypeName(g.pic.type)}</div>
            <div className="text-zinc-500 dark:text-zinc-400">
              {g.pic.width}×{g.pic.height} · {formatBytes(g.pic.size)} · {g.pic.mime}
            </div>
            <div className="text-zinc-500 dark:text-zinc-400">
              {t("workspace.onTracksOf", {
                n: albumTracks?.filter((track) => track.pictures.some((pic) => pic.hash === g.pic.hash && pic.type === g.pic.type)).length ?? g.ids.length,
                total: albumSize ?? selected.length,
              })}
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              {/* Hide "Use as cover" if the picture is already the front cover of every selected track. */}
              {!(g.pic.type === 3 && !wholeAlbum && g.ids.length === selected.length) && (
                <Button
                  size="sm"
                  disabled={!decoded(g.pic.hash)?.data}
                  icon={Check}
                  onClick={() => void applyHash(g.pic.hash)}
                  title={wholeAlbum ? t("workspace.setAsCover") : t("workspace.setAsCoverOfThe")}
                >
                  {t("workspace.useAsCover")}
                </Button>
              )}
              {!wholeAlbum && g.pic.type === 3 && albumTracks?.some((track) => !track.pictures.some((pic) => pic.type === 3 && pic.hash === g.pic.hash)) && (
                <Button disabled={!decoded(g.pic.hash)?.data} size="sm" icon={Check} data-testid="cover-extend" onClick={() => void applyHash(g.pic.hash, true)}>
                  {t("workspace.extendCover")}
                </Button>
              )}
              <Button disabled={!decoded(g.pic.hash)?.data} size="sm" icon={Crop} onClick={() => setCrop(g)} title={t("crop.titleHint")} data-testid="crop-open">
                {t("crop.button")}
              </Button>
              <Button size="sm" variant="danger-ghost" icon={Trash2} onClick={() => void removeCovers("remove", g.pic.hash)}>
                {t("common.remove")}
              </Button>
            </div>
          </div>
        </div>
      ))}
      {without > 0 && (
        <p className="flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400">
          <AlertTriangle size={12} aria-hidden />
          {without === selected.length ? t("workspace.noCover") : t("workspace.tracksWithoutCoverN", { n: without })}
        </p>
      )}
      {albumSize !== undefined && !wholeAlbum && albumSize > ids.length && (
        <p className="text-xs text-amber-700 dark:text-amber-400">{t("workspace.coverSelection", { n: ids.length, total: albumSize })}</p>
      )}
      <label className="flex items-center gap-1.5 text-xs">
        <input type="checkbox" checked={wholeAlbum} onChange={(e) => setWholeAlbum(e.target.checked)} />
        {t("workspace.scopeWholeAlbum")}
      </label>
      <div className="flex flex-wrap gap-1">
        <Button size="sm" icon={Upload} onClick={() => fileRef.current?.click()}>
          {t("workspace.upload")}
        </Button>
        <Button size="sm" icon={Folder} onClick={() => setFolder(true)}>
          {t("workspace.chooseFromFolder")}
        </Button>
        {firstAlbum !== undefined && <CoverSearchButton albumId={firstAlbum} />}
        <Button size="sm" variant="danger-ghost" icon={Trash2} disabled={groups.size === 0} onClick={() => void removeCovers("remove_all")}>
          {t("workspace.removeAll")}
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
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.dropAJpeg")}</p>
      {crop && <CropDialog pic={crop.pic} trackIds={crop.ids} wholeAlbum={wholeAlbum} onClose={() => setCrop(null)} />}
      {folder && firstAlbum !== undefined && (
        <FolderImages
          albumId={firstAlbum}
          onClose={() => setFolder(false)}
          onPick={async (path, hash) => {
            setFolder(false);
            try {
              const pic = await api.importPicture(path, hash);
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
  onPick: (path: string, hash: string) => void;
}) {
  const t = useT();
  const q = useQuery({ queryKey: ["album-images", albumId], queryFn: () => api.albumImages(albumId) });
  return (
    <Dialog open onClose={onClose} title={t("workspace.imagesInThe")} size="md" footer={<Button onClick={onClose}>{t("common.close")}</Button>}>
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
          <Spinner /> {t("common.loading")}
        </p>
      )}
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      {q.data && q.data.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("workspace.noJpegPng")}</p>}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {(q.data ?? []).map((img) => (
          <FolderCard key={img.path} img={img} onPick={onPick} />
        ))}
      </div>
    </Dialog>
  );
}


function FolderCard({ img, onPick }: { img: FolderImage; onPick: (path: string, hash: string) => void }) {
  const t = useT();
  const source = useSourceImage(img.path);
  return (
          <button
            disabled={!source?.hash}
            className="rounded-md border border-zinc-200 p-2 text-left text-xs hover:border-indigo-500 dark:border-zinc-700"
            onClick={() => source?.hash && onPick(img.path, source.hash)}
            data-testid="folder-image"
            title={img.path}
          >
            <img src={source?.url} alt="" className="mb-1 aspect-square w-full rounded object-cover" />
            {source?.error && <span>{t("coverSearch.imageUnavailable")}</span>}
            <div className="flex items-center gap-1 truncate font-medium">
              <span className="truncate">{img.name}</span>
              {img.preferred && <Star size={12} aria-label={t("workspace.suggestedImage")} className="shrink-0 fill-current text-indigo-600 dark:text-indigo-400" />}
            </div>
            <div className="text-zinc-500 dark:text-zinc-400">
              {img.width}×{img.height} · {formatBytes(img.size)}
            </div>
            <div className="truncate text-zinc-500 dark:text-zinc-400">{img.folder}</div>
          </button>
  );
}
