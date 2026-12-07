import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { albumTitle } from "../lib";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";
import { useT } from "../i18n";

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
  const t = useT();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: open });
  const [target, setTarget] = useState<string>("new");
  const list = albums.data ?? [];
  return (
    <Dialog
      open={open}
      title={t("workspace.moveN", { n: trackIds.length })}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="primary"
            onClick={async () => {
              const res = await actions.move(trackIds, target === "new" ? null : Number(target));
              if (res) {
                onClose();
                onDone?.(res.album_id);
              }
            }}
          >
            {t("workspace.moveN", { n: trackIds.length })}
          </Button>
        </>
      }
    >
      <Field label={t("workspace.targetAlbum")}>
        <select
          className="select"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          aria-label={t("workspace.targetAlbum")}
        >
          <option value="new">{t("workspace.newAlbum")}</option>
          {list.map((a) => (
            <option key={a.id} value={a.id}>
              {label(a)}
            </option>
          ))}
        </select>
      </Field>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t("workspace.tagsAreNot")}
      </p>
    </Dialog>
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
  const t = useT();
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
    <Dialog
      open={open}
      title={t("workspace.mergeAlbums")}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="primary"
            disabled={!valid}
            onClick={async () => {
              const res = await actions.merge([...picked], target as number);
              if (res) {
                onClose();
                onDone?.(res.album_id);
              }
            }}
          >
            {chosen.length > 1 ? t("workspace.mergeN", { n: chosen.length }) : t("workspace.mergeAlbum")}
          </Button>
        </>
      }
    >
      <p className="text-sm text-zinc-600 dark:text-zinc-400">
        {t("workspace.pickTheAlbums")}
      </p>
      <ul className="max-h-72 space-y-1 overflow-auto text-sm" data-testid="merge-list">
        {list.map((a) => (
          <li key={a.id} className="flex items-center gap-2">
            <input
              type="checkbox"
              aria-label={t("workspace.includeNamed", { name: albumTitle(a) })}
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
              aria-label={t("workspace.destinationNamed", { name: albumTitle(a) })}
              disabled={!picked.has(a.id)}
              checked={target === a.id}
              onChange={() => setTarget(a.id)}
            />
            <span className="truncate">{label(a)}</span>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}
