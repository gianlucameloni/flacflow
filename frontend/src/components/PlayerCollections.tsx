import { useListeners } from "../audio/listeners";
import { Download, Heart, ListEnd, Pencil, Play, Share2, Trash2 } from "lucide-react";
import { memo, useState } from "react";
import type { LibraryTrackAvailability } from "../api/types";
import { clearListeningHistory, setListeningHistory, toggleLibraryFavorite, useLibraryListening } from "../audio/libraryListening";
import {
  exportLibraryPlaylist, findLibraryPlaylist, type ManualLibraryPlaylist, readLibraryPlaylists,
  renameLibraryPlaylist, saveLibraryPlaylist, useLibraryAvailability, writeLibraryPlaylists,
} from "../audio/libraryPlaylists";
import type { PlayItem } from "../audio/playQueue";
import { fmtDateTime, useT } from "../i18n";
import { usePlayer } from "./Player";
import { SharePlaylistDialog } from "./SharedLibraryCollections";
import { toast } from "./Toast";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type Confirmation = { type: "delete" | "replace" | "rename"; playlist: ManualLibraryPlaylist } | { type: "clear" };
const availabilityLabel = {
  offline: "player.collectionOffline", stale: "player.collectionStale", missing: "player.collectionMissing",
} as const;

export const PlayerFavoriteButton = memo(function PlayerFavoriteButton({ item }: { item: PlayItem }) {
  const t = useT();
  const { favorites } = useLibraryListening();
  const favorite = favorites.some((row) => row.libraryId === item.libraryId);
  return <Button icon={Heart} size="sm" variant="ghost" aria-pressed={favorite}
    onClick={() => { if (!toggleLibraryFavorite(item)) toast(t("player.collectionStorageError"), "error"); }}>
    {t(favorite ? "player.removeFavorite" : "player.addFavorite")}
  </Button>;
});

export const PlayerCollections = memo(function PlayerCollections() {
  const t = useT();
  const p = usePlayer();
  const { favorites, historyEnabled, history } = useLibraryListening();
  const [playlists, setPlaylists] = useState(readLibraryPlaylists);
  const [name, setName] = useState("");
  const { id } = useListeners();
  const [share, setShare] = useState<{ name: string; items: PlayItem[]; personalId?: number }>();
  const [newName, setNewName] = useState("");
  const [confirm, setConfirm] = useState<Confirmation>();
  const [conflict, setConflict] = useState(false);
  const [exporting, setExporting] = useState<string>();
  const [exportMessage, setExportMessage] = useState<{ id: string; text: string; error?: boolean }>();
  const availability = useLibraryAvailability([...favorites, ...history.map(({ item }) => item), ...playlists.flatMap(({ items }) => items)]);
  const statusOf = (item: PlayItem) => availability.data?.[item.libraryId!];
  const availableItems = (items: PlayItem[]) => items.filter((item) => statusOf(item) === "available");
  const queue = p.queue.entries.map((entry) => entry.item);
  const canSave = queue.length > 0 && queue.every((item) => !!item.libraryId);
  const storageError = () => toast(t("player.collectionStorageError"), "error");

  function save(replaceId?: string) {
    if (!saveLibraryPlaylist(name, queue, replaceId)) { storageError(); return; }
    setPlaylists(readLibraryPlaylists());
    setConfirm(undefined);
    setName("");
  }

  function requestSave() {
    const existing = findLibraryPlaylist(name);
    if (existing) setConfirm({ type: "replace", playlist: existing });
    else save();
  }

  function rename(playlist: ManualLibraryPlaylist) {
    if (findLibraryPlaylist(newName, playlist.id)) { setConflict(true); return; }
    if (!renameLibraryPlaylist(playlist.id, newName)) { storageError(); return; }
    setPlaylists(readLibraryPlaylists());
    setConfirm(undefined);
  }

  function applyConfirmation() {
    if (!confirm) return;
    switch (confirm.type) {
      case "replace": save(confirm.playlist.id); return;
      case "rename": rename(confirm.playlist); return;
      case "delete":
        if (!writeLibraryPlaylists(readLibraryPlaylists().filter((playlist) => playlist.id !== confirm.playlist.id))) {
          storageError(); return;
        }
        setPlaylists(readLibraryPlaylists());
        break;
      case "clear":
        if (!clearListeningHistory()) { storageError(); return; }
        break;
    }
    setConfirm(undefined);
  }

  async function download(playlist: ManualLibraryPlaylist) {
    setExporting(playlist.id);
    setExportMessage(undefined);
    try {
      const { exported, skipped } = await exportLibraryPlaylist(playlist.name, playlist.items);
      if (!exported) setExportMessage({ id: playlist.id, text: t("player.collectionExportEmpty") });
      else if (skipped) setExportMessage({ id: playlist.id, text: t("player.collectionExportSkipped", { n: skipped }) });
    } catch (error) {
      setExportMessage({ id: playlist.id, text: error instanceof Error ? error.message : t("player.collectionExportError"), error: true });
    } finally {
      setExporting(undefined);
    }
  }

  const renderTrack = (item: PlayItem, key: number | string, time?: string, favorite = false) => {
    const status = statusOf(item);
    return <CollectionTrack key={key} item={item} status={status} time={time} favorite={favorite}
      onPlay={() => p.playNow([item])} onAppend={() => p.append([item])} />;
  };

  return <>
    {canSave && <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); requestSave(); }}>
      <label className="min-w-40 flex-1 text-sm">{t("player.playlistName")}
        <input className="input mt-1 w-full" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
      </label>
      <Button type="submit" disabled={!name.trim()}>{t("player.savePlaylist")}</Button>
      {id && <Button onClick={() => setShare({ name, items: queue, personalId: id })}>{t("personal.saveQueue")}</Button>}
      <Button icon={Share2} onClick={() => setShare({ name, items: queue })}>{t("shared.shareQueue")}</Button>
    </form>}
    {(playlists.length > 0 || favorites.length > 0 || history.length > 0) && availability.isError &&
      <div role="status" className="flex items-center justify-between gap-2 text-sm">
        <span>{t("player.collectionAvailabilityError")}</span>
        <Button size="sm" onClick={() => void availability.refetch()}>{t("common.retry")}</Button>
      </div>}
    {playlists.length > 0 && <section aria-labelledby="player-playlists-label" className="space-y-2">
      <h3 id="player-playlists-label" className="text-sm font-semibold">{t("player.savedPlaylists")}</h3>
      <ul className="divide-y divide-zinc-200 rounded-control border border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700">
        {playlists.map((playlist) => {
          const available = availableItems(playlist.items);
          const unavailable = availability.data ? playlist.items.length - available.length : 0;
          return <li key={playlist.id} className="space-y-1 px-2 py-1" data-testid="library-playlist">
            <div className="flex flex-wrap items-center justify-between gap-1">
              <span className="min-w-0 flex-1 break-words text-sm">{playlist.name} · {t("count.track", { n: playlist.items.length })}</span>
              {unavailable > 0 && <Badge tone="warn">{t("player.collectionUnavailable", { n: unavailable })}</Badge>}
              <Button icon={Play} size="sm" variant="ghost" iconOnly label={t("player.queuePlay", { title: playlist.name })}
                disabled={available.length === 0} onClick={() => p.playNow(available)} />
              <Button icon={ListEnd} size="sm" variant="ghost" iconOnly label={t("player.appendTrack", { title: playlist.name })}
                disabled={available.length === 0} onClick={() => p.append(available)} />
              <Button icon={Download} size="sm" variant="ghost" iconOnly label={t("player.collectionExport", { name: playlist.name })}
                disabled={!!exporting} onClick={() => void download(playlist)} />
              {id && <Button size="sm" onClick={() => setShare({ name: playlist.name, items: playlist.items, personalId: id })}>{t("personal.copy")}</Button>}
              <Button icon={Share2} size="sm" variant="ghost" iconOnly label={t("shared.shareCopy", { name: playlist.name })}
                onClick={() => setShare({ name: playlist.name, items: playlist.items })} />
              <Button icon={Pencil} size="sm" variant="ghost" iconOnly label={t("player.collectionRename", { name: playlist.name })}
                onClick={() => { setNewName(playlist.name); setConflict(false); setConfirm({ type: "rename", playlist }); }} />
              <Button icon={Trash2} size="sm" variant="ghost" iconOnly label={t("player.queueRemove", { title: playlist.name })}
                onClick={() => setConfirm({ type: "delete", playlist })} />
            </div>
            <details className="text-sm">
              <summary className="cursor-pointer text-xs text-zinc-600 dark:text-zinc-300">{t("player.collectionTracks")}</summary>
              <ol className="mt-1 max-h-56 divide-y divide-zinc-200 overflow-auto dark:divide-zinc-700">
                {playlist.items.map((item, index) => renderTrack(item, index))}
              </ol>
            </details>
            {exportMessage?.id === playlist.id && <p role={exportMessage.error ? "alert" : "status"} className="pb-1 text-xs">
              {exportMessage.text}
            </p>}
          </li>;
        })}
      </ul>
    </section>}
    {favorites.length > 0 && <details className="rounded-control border border-zinc-200 px-2 py-1 dark:border-zinc-700">
      <summary className="cursor-pointer py-1 text-sm font-semibold">{t("player.favorites")}</summary>
      <ul className="max-h-56 divide-y divide-zinc-200 overflow-auto dark:divide-zinc-700">
        {favorites.map((item) => renderTrack(item, item.libraryId!, undefined, true))}
      </ul>
    </details>}
    <details className="rounded-control border border-zinc-200 px-2 py-1 dark:border-zinc-700">
      <summary className="cursor-pointer py-1 text-sm font-semibold">{t("player.history")}</summary>
      <div className="flex flex-wrap items-center justify-between gap-2 py-1 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={historyEnabled}
          onChange={(e) => { if (!setListeningHistory(e.target.checked)) storageError(); }} />{t("player.saveHistory")}</label>
        {history.length > 0 && <Button size="sm" onClick={() => setConfirm({ type: "clear" })}>{t("player.clearHistory")}</Button>}
      </div>
      {history.length > 0 && <ol className="max-h-56 divide-y divide-zinc-200 overflow-auto dark:divide-zinc-700">
        {history.map(({ item, playedAt }) => renderTrack(item, item.libraryId!, playedAt))}
      </ol>}
    </details>
    {share && <SharePlaylistDialog personalId={share.personalId} initialName={share.name} items={share.items} close={() => setShare(undefined)} />}
    {confirm && <Dialog enterPrimary open destructive={confirm.type !== "rename"} onClose={() => setConfirm(undefined)}
      title={confirm.type === "clear" ? t("player.clearHistoryConfirm") : confirm.type === "rename" ? t("player.collectionRename", { name: confirm.playlist.name })
        : confirm.type === "replace" ? t("player.collectionReplace", { name: confirm.playlist.name }) : t("player.collectionDelete", { name: confirm.playlist.name })}
      footer={<>
        <Button onClick={() => setConfirm(undefined)}>{t("common.cancel")}</Button>
        <Button variant={confirm.type === "rename" ? "primary" : "danger"} onClick={applyConfirmation}
          disabled={confirm.type === "rename" && !newName.trim()}>{t(confirm.type === "rename" ? "common.save"
          : confirm.type === "clear" ? "player.clearHistory" : confirm.type === "replace" ? "player.collectionReplaceAction" : "common.remove")}</Button>
      </>}>
      {confirm.type === "rename" && <form onSubmit={(e) => { e.preventDefault(); if (newName.trim()) applyConfirmation(); }}>
        <label className="block text-sm">{t("player.playlistName")}
          <input className="input mt-1 w-full" value={newName} maxLength={120}
            onChange={(e) => { setNewName(e.target.value); setConflict(false); }} />
        </label>
        {conflict && <p role="alert" className="mt-1 text-sm text-red-600 dark:text-red-400">{t("player.collectionNameConflict")}</p>}
      </form>}
    </Dialog>}
  </>;
});

function CollectionTrack({ item, status, time, favorite, onPlay, onAppend }: {
  item: PlayItem; status?: LibraryTrackAvailability; time?: string; favorite: boolean; onPlay: () => void; onAppend: () => void;
}) {
  const t = useT();
  const available = status === "available";
  return <li className="flex flex-wrap items-center gap-1 px-1 py-1">
    <div className="min-w-24 flex-1 text-sm">
      <p className="truncate" title={item.title}>{item.title}</p>
      <p className="truncate text-xs text-zinc-500 dark:text-zinc-400">{[item.artist, item.album, time && fmtDateTime(time)].filter(Boolean).join(" · ")}</p>
    </div>
    {status && !available && <Badge tone="warn">{t(availabilityLabel[status])}</Badge>}
    <Button icon={Play} iconOnly size="sm" variant="ghost" label={t("player.queuePlay", { title: item.title })} disabled={!available} onClick={onPlay} />
    <Button icon={ListEnd} iconOnly size="sm" variant="ghost" label={t("player.appendTrack", { title: item.title })} disabled={!available} onClick={onAppend} />
    {favorite && <Button icon={Trash2} iconOnly size="sm" variant="ghost" label={t("player.removeFavorite")}
      onClick={() => { if (!toggleLibraryFavorite(item)) toast(t("player.collectionStorageError"), "error"); }} />}
  </li>;
}
