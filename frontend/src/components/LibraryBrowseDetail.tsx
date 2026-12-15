import { useQuery } from "@tanstack/react-query";
import { ListStart, ListEnd, Play } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, LibraryQuery } from "../api/types";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { LibraryCover } from "./LibraryNotice";
import { libraryParams, libraryPlayTrack } from "./libraryBrowse";
import { SimilarMusic } from "./SimilarMusic";
import { usePlayer } from "./Player";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function LibraryBrowseDetail({ album, query, filtered, close }: {
  album: LibraryAlbum;
  query: LibraryQuery;
  filtered: boolean;
  close: () => void;
}) {
  const t = useT();
  const player = usePlayer();
  const [matchesOnly, setMatchesOnly] = useState(false);
  const [copy, setCopy] = useState(album.id);
  const detail = useQuery({
    queryKey: ["library", "detail", copy, query],
    queryFn: ({ signal }) => api.libraryBrowseAlbum(copy, libraryParams(query), signal),
    retry: false,
  });
  const a = detail.data?.album ?? album;
  const tracks = detail.data?.tracks ?? [];
  const available = tracks.filter((tr) => tr.available);
  const matched = available.filter((tr) => tr.matched);
  const queueItems = (filtered ? matched : available).map(tr => libraryPlayTrack(tr, a));
  function play(list: typeof tracks, id?: number) {
    const queue = list.map((tr) => libraryPlayTrack(tr, a));
    const first = id === undefined ? queue[0] : queue.find((item) => item.id === -id);
    if (first) player.play(first, queue, 0);
  }
  return <Dialog open size="lg" testId="library-detail" title={a.title}
    subtitle={[a.artist, a.edition, a.provider].filter(Boolean).join(" · ")}
    onClose={close} footer={<Button onClick={close}>{t("common.close")}</Button>}>
    {!!album.variants?.length && <div className="flex flex-wrap items-center gap-2 text-sm">
      {t("library.copies")}
      {album.variants.map(v => <Button key={v.id} size="sm" aria-pressed={copy === v.id}
        variant={copy === v.id ? "primary" : "secondary"} onClick={() => setCopy(v.id)}>{v.codec}</Button>)}
    </div>}
    <div className="flex items-start gap-4">
      <div className="w-24 shrink-0"><LibraryCover album={a} /></div>
      <div className="min-w-0 space-y-2">
        <p className="text-sm">{t("count.track", { n: a.track_count })} · {a.formats.join(" / ")}</p>
        <p className="break-all text-xs text-zinc-500 dark:text-zinc-400">{a.folder}</p>
        {a.source && <p className="break-all text-xs text-zinc-500 dark:text-zinc-400">{t("common.source")} · {a.source}</p>}
        {filtered && detail.data && <p className="text-sm">
          {t("library.matchCount", { n: detail.data.album.matched_tracks, total: a.track_count })}
        </p>}
        <div className="flex flex-wrap gap-2">
          {filtered && detail.data && <Button icon={Play} size="sm" variant="primary" disabled={!matched.length}
            onClick={() => play(matched)}>{t("library.playMatches")}</Button>}
          {available.length > 0 && <Button icon={Play} size="sm" onClick={() => play(available)}>{t("library.play")}</Button>}
          <Button size="sm" disabled={!queueItems.length} onClick={() => player.playNext(queueItems)}>{t("player.playNext")}</Button>
          <Button size="sm" disabled={!queueItems.length} onClick={() => player.append(queueItems)}>{t("player.appendQueue")}</Button>
        </div>
      </div>
    </div>
    {detail.isPending && <p role="status">{t("common.loading")}</p>}
    {detail.error && <Alert tone="error">{detail.error.message}</Alert>}
    {detail.data && tracks.length > available.length && <Alert tone="warn">{t("library.missing")}</Alert>}
    {filtered && detail.data && <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={matchesOnly} onChange={(e) => setMatchesOnly(e.target.checked)} />
      {t("library.showMatches")}
    </label>}
    <ol className="divide-y divide-zinc-200 dark:divide-zinc-800">
      {tracks.filter((tr) => !matchesOnly || tr.matched).map((tr) => {
        const active = player.current?.id === -tr.id;
        return <li key={tr.id} className="relative">
          <div className="flex items-center gap-1 pr-8">
            <button type="button" className="flex min-w-0 flex-1 items-center gap-3 rounded px-2 py-2 text-left text-sm hover:bg-zinc-100 disabled:opacity-50 aria-current:bg-indigo-50 dark:hover:bg-zinc-800 dark:aria-current:bg-indigo-950"
              aria-current={active ? "true" : undefined} disabled={!tr.available}
              title={tr.path} onClick={() => active ? player.toggle() : play(matchesOnly ? matched : available, tr.id)}>
              <span className="w-10 shrink-0 text-right tabular-nums">{[tr.disc, tr.track].filter((n) => n != null).join(".")}</span>
              <span className="min-w-0 flex-1 break-words">{tr.title}
                {tr.artist && tr.artist !== a.artist && <span className="block text-xs">{tr.artist}</span>}
              </span>
              {filtered && tr.matched && <Badge tone="info">{t("library.match")}</Badge>}
              <span className="hidden text-xs text-zinc-500 sm:block dark:text-zinc-400">{tr.format}</span>
              <span className="tabular-nums">{formatDuration(tr.duration)}</span>
              {active && player.playing ? t("player.pause") : t("player.play")}
            </button>
            {tr.available && <>
              <Button icon={ListStart} size="sm" variant="ghost" iconOnly label={t("player.playNextTrack", { title: tr.title })}
                onClick={() => player.playNext([libraryPlayTrack(tr, a)])} />
              <Button icon={ListEnd} size="sm" variant="ghost" iconOnly label={t("player.appendTrack", { title: tr.title })}
                onClick={() => player.append([libraryPlayTrack(tr, a)])} />
            </>}
          </div>
          {tr.available && <SimilarMusic compact trackId={tr.id} artist={tr.artist} title={tr.title} />}
        </li>;
      })}
    </ol>
  </Dialog>;
}
