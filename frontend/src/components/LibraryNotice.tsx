import { useQuery } from "@tanstack/react-query";
import { Disc3, ListEnd, ListOrdered, ListStart, Play } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, LibraryAlbum } from "../api/types";
import { useT } from "../i18n";
import { albumTitle, formatDuration } from "../lib";
import { toLibraryPlayItem, usePlayer } from "./Player";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Loading } from "./ui/QueryState";

const PurchaseCompare = lazy(() => import("./PurchaseCompare").then(m => ({ default: m.PurchaseCompare })));

export function LibraryCover({ album }: { album: Pick<LibraryAlbum, "id" | "cover" | "available"> }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="grid aspect-square w-full place-items-center overflow-hidden rounded-cover bg-zinc-100 text-zinc-400 dark:bg-zinc-800">
      {album.available && album.cover && !failed
        ? <img src={`api/library/albums/${album.id}/cover`} loading="lazy" alt="" className="h-full w-full object-contain" onError={() => setFailed(true)} />
        : <Disc3 className="h-1/3 w-1/3" aria-hidden />}
    </span>
  );
}

export function LibraryDetail({ album, close }: { album: LibraryAlbum; close: () => void }) {
  const t = useT();
  const player = usePlayer();
  const detail = useQuery({ queryKey: ["library", "detail", album.id], queryFn: () => api.libraryAlbum(album.id), retry: false });
  const a = detail.data?.album ?? album;
  const tracks = detail.data?.tracks ?? [];
  const queue = tracks.filter((tr) => a.available && tr.available).map((tr) => toLibraryPlayItem(tr, a));
  return (
    <Dialog open size="lg" testId="library-detail" title={a.title} subtitle={[a.artist, a.edition, a.provider].filter(Boolean).join(" · ")}
      onClose={close} footer={<>
        <Button icon={ListOrdered} onClick={player.openDetails}>{t("player.nowPlaying")}</Button>
        <Button onClick={close}>{t("common.close")}</Button>
      </>}>
      <div className="flex items-center gap-4">
        <div className="w-24 shrink-0"><LibraryCover album={a} /></div>
        <div className="min-w-0 space-y-1">
          <div className="text-sm">{t("count.track", { n: a.track_count })} · {a.formats.join(" / ")}</div>
          <div className="break-all text-xs text-zinc-500 dark:text-zinc-400">{a.folder}</div>
          {a.source && <div className="break-all text-xs text-zinc-500 dark:text-zinc-400">{t("common.source")} · {a.source}</div>}
          {queue.length > 0 && <div className="flex flex-wrap gap-2">
            <Button icon={Play} size="sm" onClick={() => player.playNow(queue)}>{t("library.play")}</Button>
            <Button icon={ListStart} size="sm" onClick={() => player.playNext(queue)}>{t("player.playNext")}</Button>
            <Button icon={ListEnd} size="sm" onClick={() => player.append(queue)}>{t("player.appendQueue")}</Button>
          </div>}
        </div>
      </div>
      {detail.isPending && <Loading />}
      {detail.error && <Alert tone="error">{detail.error.message}</Alert>}
      {(!a.available || tracks.length > queue.length) && <Alert tone="warn">{t("library.missing")}</Alert>}
      <ol className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {tracks.map((tr) => {
          const item = queue.find((q) => q.libraryId === tr.id);
          const active = player.current?.libraryId === tr.id;
          return <li key={tr.id} className="flex items-center">
            <button type="button" className="flex w-full items-center gap-3 rounded-chip px-2 py-2 text-left text-sm hover:bg-zinc-100 disabled:opacity-50 aria-current:bg-indigo-50 dark:hover:bg-zinc-800 dark:aria-current:bg-indigo-950"
              aria-current={active ? "true" : undefined} disabled={!item}
              title={tr.path} onClick={() => active ? player.toggle() : item && player.play(item, queue, 0)}>
              <span className="w-10 shrink-0 text-right tabular-nums">{[tr.disc, tr.track].filter((n) => n != null).join(".")}</span>
              <span className="min-w-0 flex-1 break-words">{tr.title}
                {tr.artist && tr.artist !== a.artist && <span className="block text-xs">{tr.artist}</span>}
              </span>
              <span className="hidden text-xs text-zinc-500 sm:block dark:text-zinc-400">{tr.format}</span>
              <span className="tabular-nums">{formatDuration(tr.duration)}</span>
              {active && player.playing ? t("player.pause") : t("player.play")}
            </button>
            {item && <>
              <Button icon={ListStart} size="sm" variant="ghost" iconOnly label={t("player.playNextTrack", { title: tr.title })}
                onClick={() => player.playNext([item])} />
              <Button icon={ListEnd} size="sm" variant="ghost" iconOnly label={t("player.appendTrack", { title: tr.title })}
                onClick={() => player.append([item])} />
            </>}
          </li>;
        })}
      </ol>
    </Dialog>
  );
}

function resolution(rows: [number, number][]) {
  return rows.map(([bits, rate]) => `${bits}/${rate / 1000}`).join(", ");
}

export function useLibraryHints(workspaceId: number | null | undefined, albums: AlbumSummary[]) {
  const folders = useQuery({ queryKey: ["library", "folders"], queryFn: api.libraryFolders, enabled: !!workspaceId });
  const matches = useQuery({
    queryKey: ["albums", "library", workspaceId], queryFn: api.libraryMatches,
    enabled: !!workspaceId && !!folders.data?.length && !!albums.length,
  });
  const [ignored, setIgnored] = useState<Set<string>>(() => {
    try { return new Set(JSON.parse(sessionStorage.getItem("library.ignored") ?? "[]")); }
    catch { return new Set(); }
  });
  const key = (id: number, other: number) => `${workspaceId}/${id}/${other}`;
  function toggle(id: number, other: number) {
    const next = new Set(ignored);
    const k = key(id, other);
    if (!next.delete(k)) next.add(k);
    setIgnored(next);
    try { sessionStorage.setItem("library.ignored", JSON.stringify([...next])); }
    catch { /* The current view still remembers the choice. */ }
  }
  const found = folders.data?.length && matches.data?.workspace_id === workspaceId ? matches.data : undefined;
  const rows = (id: number) => found?.albums[id] ?? [];
  const hidden = (id: number, other: number) => ignored.has(key(id, other));
  const ids = new Set(albums.filter(a => rows(a.id).some(m => !hidden(a.id, m.album.id))).map(a => a.id));
  return { ids, hidden, toggle, rows, error: matches.error || folders.error };
}

export function LibraryNotice({ hints, albums, review }: {
  hints: ReturnType<typeof useLibraryHints>; albums: AlbumSummary[]; review: boolean;
}) {
  const t = useT();
  const [comparison, compare] = useState<{ id: number; other: LibraryAlbum }>();
  const [selected, setSelected] = useState<LibraryAlbum>();
  if (hints.error) return <Alert tone="warn">{t("library.failed")}</Alert>;
  const matched = albums.filter((a) => hints.rows(a.id).length && (review || hints.ids.has(a.id)));
  if (!matched.length) return null;
  return <>
    <Alert data-testid="library-notice">
      <details open={review || undefined}>
        <summary className="cursor-pointer font-medium">{t("library.notice", { n: matched.length })}</summary>
        <p className="my-2">{t("library.hints")}</p>
        {matched.map((a) => <div key={a.id} className="border-t border-current/20 py-2">
          <strong>{albumTitle(a)}</strong> · <span className="break-all">{a.folder_rel}</span>
          {hints.rows(a.id).filter(m => review || !hints.hidden(a.id, m.album.id)).map((m) => (
            <div key={m.album.id} className="mt-1 flex flex-wrap items-center gap-2">
              <Badge tone="info">{m.kind === "audio"
                ? t(m.partial ? "library.partial" : "library.audio", { n: m.matched_tracks, total: m.workspace_tracks, other: m.library_tracks })
                : t(m.kind === "release" ? "library.release" : m.basis.includes("external") ? "align.product" : m.basis.includes("discogs_id") ? "publication.discogs"
                  : m.basis.includes("barcode_key") ? "publication.barcode" : m.basis.includes("group") ? "library.sameGroup"
                  : m.basis.includes("tags") ? "library.metadata" : "library.sameFamily")}</Badge>
              {!!m.isrc_common && <Badge>{t("align.codes", { common: m.isrc_common, a: m.isrc_incoming ?? 0, b: m.isrc_existing ?? 0 })}</Badge>}
              {m.different_edition && <Badge>{t(m.edition_unspecified ? "publication.unspecified" : "library.otherEdition")}</Badge>}
              {m.publication_differences?.some(key => key !== "EDITION") &&
                <Badge>{t("publication.differences", { tags: m.publication_differences.filter(key => key !== "EDITION").join(", ") })}</Badge>}
              {m.different_resolution && <Badge>{t("library.otherQuality", {
                incoming: resolution(m.incoming_resolution), indexed: resolution(m.resolution),
              })}</Badge>}
              <button type="button" className="link min-w-0 break-all text-left" onClick={() => setSelected(m.album)}>
                {m.album.artist} · {m.album.title} · {m.album.folder}
              </button>
              <Button size="sm" onClick={() => compare({ id: a.id, other: m.album })}>{t("purchase.compare")}</Button>
              {a.purchase_choice?.library_id === m.album.id && <Badge tone="info">{t(a.purchase_choice.action === "skip" ? "purchase.skip" : a.purchase_choice.action === "both" ? "purchase.both" : "purchase.saved")}</Badge>}
              <Button size="sm" variant="ghost" onClick={() => hints.toggle(a.id, m.album.id)}>
                {t(hints.hidden(a.id, m.album.id) ? "library.restoreMatch" : "library.ignoreMatch")}
              </Button>
              {!m.album.available && <Badge tone="warn">{t("library.offline")}</Badge>}
            </div>
          ))}
        </div>)}
      </details>
    </Alert>
    {comparison && <Suspense fallback={null}><PurchaseCompare {...comparison} close={() => compare(undefined)} /></Suspense>}
    {selected && <LibraryDetail album={selected} close={() => setSelected(undefined)} />}
  </>;
}
