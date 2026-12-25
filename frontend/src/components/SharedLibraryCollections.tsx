import { createContext, useContext } from "react";
import { useListeners } from "../audio/listeners";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Download, Heart, ListEnd, ListMusic, Pencil, Play, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import type { SharedEntry, SharedPlaylistDetail } from "../api/types";
import { exportLibraryPlaylist } from "../audio/libraryPlaylists";
import { isLibraryPlayItem, type PlayItem } from "../audio/playQueue";
import { sharedCollectionsKey, sharedPlayItem } from "../audio/sharedCollections";
import { listeningDataKey } from "../audio/sharedListening";
import { useT } from "../i18n";
import { usePlayer } from "./Player";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { NavItem } from "./ui/NavItem";
import { Dialog } from "./ui/Dialog";

const Scope = createContext(0);
const personal = {
  "shared.title": "personal.title", "shared.playlists": "personal.playlists", "shared.favorites": "personal.favorites",
  "shared.shareTitle": "personal.shareTitle", "shared.share": "common.save", "shared.shareHelp": "personal.help",
  "shared.saved": "personal.saved", "shared.new": "personal.new", "shared.emptyPlaylists": "personal.emptyPlaylists",
  "shared.emptyFavorites": "personal.emptyFavorites", "shared.addFavorite": "personal.addFavorite",
  "shared.removeFavorite": "personal.removeFavorite", "shared.edit": "personal.edit",
  "shared.removePlaylist": "personal.removePlaylist",
} as const;

function label<K extends keyof typeof personal>(scope: number, key: K): K | typeof personal[K] {
  return scope ? personal[key] : key;
}

const muted = "text-sm text-zinc-500 dark:text-zinc-400";

export function SharedFavoriteButton({ item }: { item: PlayItem }) {
  const { id } = useListeners();
  return <>
    {id && <Scope.Provider value={id}><Favorite item={item} /></Scope.Provider>}
    <Favorite item={item} />
  </>;
}

function Favorite({ item }: { item: PlayItem }) {
  const t = useT();
  const scope = useContext(Scope);
  const qc = useQueryClient();
  const id = item.libraryId;
  const query = useQuery({
    queryKey: [...sharedCollectionsKey, scope, "favorite", id], queryFn: () => api.sharedFavorite(id!, scope),
    enabled: isLibraryPlayItem(item),
  });
  const starred = query.data?.starred === true;
  const change = useMutation({
    mutationFn: () => api.setSharedFavorite(id!, !starred, scope),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: sharedCollectionsKey }),
        qc.invalidateQueries({ queryKey: listeningDataKey }),
      ]);
    },
  });
  if (!query.data?.available && !starred) return null;
  return <Button icon={Heart} size="sm" variant="ghost" aria-pressed={starred} disabled={change.isPending}
    onClick={() => change.mutate()}>{t(starred ? label(scope, "shared.removeFavorite") : label(scope, "shared.addFavorite"))}</Button>;
}

export function SharePlaylistDialog(props: {
  initialName: string; items: PlayItem[]; close: () => void; personalId?: number;
}) {
  const scope = useContext(Scope);
  return <Scope.Provider value={props.personalId ?? scope}><SaveDialog {...props} /></Scope.Provider>;
}

function SaveDialog({ initialName, items, close }: {
  initialName: string; items: PlayItem[]; close: () => void;
}) {
  const t = useT();
  const scope = useContext(Scope);
  const qc = useQueryClient();
  const [name, setName] = useState(initialName);
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => api.createSharedPlaylist(name.trim(), items.filter(isLibraryPlayItem).map((item) => item.libraryId), scope),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sharedCollectionsKey });
      close();
      toast(t(label(scope, "shared.saved")));
    },
  });
  return <Dialog enterPrimary open size="sm" busy={save.isPending} title={t(label(scope, "shared.shareTitle"))} onClose={close}
    footer={<><Button onClick={close} disabled={save.isPending}>{t("common.cancel")}</Button>
      <Button type="submit" form="share-library-playlist" variant="primary"
        disabled={save.isPending || !name.trim()}>{t(label(scope, "shared.share"))}</Button></>}>
    <p className={muted}>{t(label(scope, "shared.shareHelp"))}</p>
    <form id="share-library-playlist" onSubmit={(event) => {
      event.preventDefault();
      if (name.trim()) save.mutate();
    }}>
      <label className="grid gap-1 text-sm">{t("player.playlistName")}
        <input className="input" value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required />
      </label>
    </form>
    {save.error && <Alert tone="error">{save.error.message}</Alert>}
  </Dialog>;
}

type CollectionTab = "playlists" | "favorites";

export function SharedLibraryCollections({ nav }: { nav?: boolean }) {
  const { id } = useListeners();
  return <>
    {id && <Scope.Provider key={id} value={id}><CollectionButton nav={nav} /></Scope.Provider>}
    <CollectionButton nav={nav} />
  </>;
}

function CollectionButton({ nav }: { nav?: boolean }) {
  const t = useT();
  const scope = useContext(Scope);
  const [open, setOpen] = useState(false);
  return <>
    {nav ? <NavItem icon={ListMusic} onClick={() => setOpen(true)}>{t(label(scope, "shared.title"))}</NavItem>
      : <Button size="sm" icon={ListMusic} onClick={() => setOpen(true)}>{t(label(scope, "shared.title"))}</Button>}
    {open && <CollectionsDialog close={() => setOpen(false)} />}
  </>;
}

function CollectionsDialog({ close }: { close: () => void }) {
  const t = useT();
  const scope = useContext(Scope);
  const qc = useQueryClient();
  const player = usePlayer();
  const [selected, setSelected] = useState<number>();
  const [tab, setTab] = useState<CollectionTab>("playlists");
  const [create, setCreate] = useState(false);
  const query = useQuery({ queryKey: [...sharedCollectionsKey, scope], queryFn: () => api.sharedCollections(scope), refetchInterval: 15_000 });
  const unstar = useMutation({
    mutationFn: (id: number) => api.setSharedFavorite(id, false, scope),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: sharedCollectionsKey }),
        qc.invalidateQueries({ queryKey: listeningDataKey }),
      ]);
    },
  });
  return <Dialog open size="lg" title={t(label(scope, "shared.title"))} onClose={close}
    footer={<Button onClick={close}>{t("common.close")}</Button>}>
    <p className={muted}>{t(label(scope, "shared.shareHelp"))}</p>
    <nav className="flex flex-wrap gap-2" aria-label={t(label(scope, "shared.title"))}>
      {(["playlists", "favorites"] as const).map((kind) => <Button key={kind} size="sm" aria-pressed={tab === kind}
        variant={tab === kind ? "primary" : "secondary"} onClick={() => { setTab(kind); setSelected(undefined); }}>
        {t(kind === "playlists" ? label(scope, "shared.playlists") : label(scope, "shared.favorites"))}
      </Button>)}
    </nav>
    {query.isPending && <p role="status">{t("common.loading")}</p>}
    {query.error && <Alert tone="error">{query.error.message}</Alert>}
    {tab === "playlists" && <>
      <Button size="sm" onClick={() => setCreate(true)}>{t(label(scope, "shared.new"))}</Button>
      {query.data?.playlists.length === 0 && <p className={muted}>{t(label(scope, "shared.emptyPlaylists"))}</p>}
      <ul className="divide-y divide-zinc-500/25">
        {query.data?.playlists.map((playlist) => <li key={playlist.id} className="py-2">
          <button type="button" className="flex w-full items-center gap-2 rounded-chip text-left text-sm hover:bg-zinc-500/10"
            onClick={() => setSelected(selected === playlist.id ? undefined : playlist.id)} aria-expanded={selected === playlist.id}>
            <span className="min-w-0 flex-1 break-words font-medium">{playlist.name}</span>
            <span className={muted}>{t("count.track", { n: playlist.count })}</span>
            <ChevronDown size={16} aria-hidden />
          </button>
          {selected === playlist.id && <PlaylistDetails id={playlist.id} deleted={() => setSelected(undefined)} />}
        </li>)}
      </ul>
    </>}
    {tab === "favorites" && <>
      {query.data?.favorites.length === 0 && <p className={muted}>{t(label(scope, "shared.emptyFavorites"))}</p>}
      <ul className="divide-y divide-zinc-500/25">
        {query.data?.favorites.map((entry) => <EntryRow key={entry.track_id} entry={entry} onPlay={(item) => {
          player.prepareAudio();
          player.playNow([item]);
        }}>
          <Button size="sm" icon={Trash2} label={t(label(scope, "shared.removeFavorite"))} iconOnly disabled={unstar.isPending}
            onClick={() => unstar.mutate(entry.track_id)} />
        </EntryRow>)}
      </ul>
    </>}
    {create && <SharePlaylistDialog initialName="" items={[]} close={() => setCreate(false)} />}
  </Dialog>;
}

function PlaylistDetails({ id, deleted }: { id: number; deleted: () => void }) {
  const t = useT();
  const scope = useContext(Scope);
  const qc = useQueryClient();
  const player = usePlayer();
  const query = useQuery({
    queryKey: [...sharedCollectionsKey, scope, "playlist", id],
    queryFn: ({ signal }) => api.sharedPlaylist(id, signal, scope), refetchInterval: 15_000,
  });
  const [editing, setEditing] = useState<SharedPlaylistDetail>();
  const [confirm, setConfirm] = useState<SharedPlaylistDetail>();
  const [exporting, setExporting] = useState(false);
  const remove = useMutation({
    meta: { inline: true },
    mutationFn: (playlist: SharedPlaylistDetail) => api.removeSharedPlaylist(playlist.id, playlist.revision, scope),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sharedCollectionsKey });
      deleted();
    },
  });
  const playlist = query.data;
  if (query.error) return <Alert tone="error">{query.error.message}</Alert>;
  if (!playlist) return <p role="status">{t("common.loading")}</p>;
  const items = playlist.items.flatMap((entry) => entry.item ? [sharedPlayItem(entry.item)] : []);
  return <div className="space-y-2 py-2">
    {playlist.comment && <p className={muted}>{playlist.comment}</p>}
    <div className="flex flex-wrap gap-2">
      <Button size="sm" icon={Play} disabled={!items.length} onClick={() => { player.prepareAudio(); player.playNow(items); }}>
        {t("player.play")}
      </Button>
      <Button size="sm" icon={ListEnd} disabled={!items.length} onClick={() => player.append(items)}>{t("player.appendQueue")}</Button>
      <Button size="sm" icon={Download} disabled={!items.length || exporting} onClick={() => {
        setExporting(true);
        void exportLibraryPlaylist(playlist.name, items).then(({ skipped }) => {
          const unavailable = skipped + playlist.items.length - items.length;
          if (unavailable) toast(t("player.collectionExportSkipped", { n: unavailable }));
        }).catch((error) => toast(error instanceof Error ? error.message : t("player.collectionExportError"), "error"))
          .finally(() => setExporting(false));
      }}>{t("shared.export")}</Button>
      <Button size="sm" icon={Pencil} onClick={() => setEditing(playlist)}>{t(label(scope, "shared.edit"))}</Button>
      <Button size="sm" icon={Trash2} onClick={() => { remove.reset(); setConfirm(playlist); }}>{t("common.remove")}</Button>
    </div>
    <ol className="max-h-64 divide-y divide-zinc-500/25 overflow-y-auto">
      {playlist.items.map((entry, index) => <EntryRow key={index} entry={entry} onPlay={(item) => {
        player.prepareAudio();
        player.playNow([item]);
      }} />)}
    </ol>
    {editing && <EditSharedPlaylist original={editing} close={() => setEditing(undefined)} />}
    {confirm && <Dialog open destructive busy={remove.isPending} title={t(label(scope, "shared.removePlaylist"), { name: confirm.name })}
      onClose={() => setConfirm(undefined)} footer={<>
        <Button onClick={() => setConfirm(undefined)} disabled={remove.isPending}>{t("common.cancel")}</Button>
        <Button variant="danger" onClick={() => remove.mutate(confirm)} disabled={remove.isPending}>{t("common.remove")}</Button>
      </>}>
      {remove.error && <Alert tone="error">{remove.error.message}</Alert>}
    </Dialog>}
  </div>;
}

function EditSharedPlaylist({ original, close }: { original: SharedPlaylistDetail; close: () => void }) {
  const t = useT();
  const scope = useContext(Scope);
  const qc = useQueryClient();
  const player = usePlayer();
  const [name, setName] = useState(original.name);
  const [entries, setEntries] = useState(original.items.map((entry) => ({
    ...entry, title: entry.item?.title ?? t("shared.unavailable"),
  })));
  const queue = player.queue.entries.map((entry) => entry.item).filter(isLibraryPlayItem);
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => api.updateSharedPlaylist(original.id, {
      name: name.trim(), revision: original.revision, track_ids: entries.map((entry) => entry.track_id),
    }, scope),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sharedCollectionsKey });
      close();
    },
    onError: () => { void qc.invalidateQueries({ queryKey: [...sharedCollectionsKey, scope, "playlist", original.id] }); },
  });
  function move(index: number, offset: -1 | 1) {
    setEntries((old) => {
      const current = [...old];
      [current[index], current[index + offset]] = [current[index + offset]!, current[index]!];
      return current;
    });
  }
  return <Dialog enterPrimary open busy={save.isPending} title={t(label(scope, "shared.edit"))} onClose={close} size="lg"
    footer={<><Button onClick={close} disabled={save.isPending}>{t("common.cancel")}</Button>
      <Button type="submit" form="edit-library-playlist" variant="primary"
        disabled={save.isPending || !name.trim()}>{t("common.save")}</Button></>}>
    <form id="edit-library-playlist" onSubmit={(event) => {
      event.preventDefault();
      if (name.trim()) save.mutate();
    }} className="space-y-3">
      <label className="grid gap-1 text-sm">{t("player.playlistName")}
        <input className="input" value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required />
      </label>
      {!!queue.length && queue.length === player.queue.entries.length && <Button size="sm" icon={ListEnd}
        onClick={() => setEntries((old) => [...old, ...queue.map((item) => ({ track_id: item.libraryId, item: null, title: item.title }))])}>
        {t("shared.appendQueue")}
      </Button>}
      <ol className="max-h-64 divide-y divide-zinc-500/25 overflow-y-auto">
        {entries.map((entry, index) => <li key={index} className="flex items-center gap-2 py-1 text-sm">
          <span className="min-w-0 flex-1 break-words">{entry.title}</span>
          <Button size="sm" icon={ChevronUp} iconOnly label={t("shared.moveUp", { title: entry.title })} disabled={index === 0} onClick={() => move(index, -1)} />
          <Button size="sm" icon={ChevronDown} iconOnly label={t("shared.moveDown", { title: entry.title })}
            disabled={index === entries.length - 1} onClick={() => move(index, 1)} />
          <Button size="sm" icon={Trash2} iconOnly label={t("player.queueRemove", { title: entry.title })}
            onClick={() => setEntries((old) => old.filter((_, position) => position !== index))} />
        </li>)}
      </ol>
      {save.error && <Alert tone="error">{save.error.message}</Alert>}
    </form>
  </Dialog>;
}

function EntryRow({ entry, onPlay, children }: {
  entry: SharedEntry; onPlay: (item: PlayItem) => void; children?: ReactNode;
}) {
  const t = useT();
  const item = entry.item;
  return <li className="flex items-center gap-2 py-1">
    <div className="min-w-0 flex-1 text-sm">
      {item ? <><p className="break-words font-medium">{item.title}</p>
        <p className={muted}>{[item.artist, item.album].filter(Boolean).join(" · ")}</p></> : t("shared.unavailable")}
    </div>
    {item && <Button size="sm" icon={Play} iconOnly label={t("player.queuePlay", { title: item.title })}
      onClick={() => onPlay(sharedPlayItem(item))} />}
    {children}
  </li>;
}
