import { useListeners } from "../audio/listeners";
import { useQuery } from "@tanstack/react-query";
import { ListEnd, Pause, Play, Shuffle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, LibraryFilters } from "../api/types";
import { useLibraryListening } from "../audio/libraryListening";
import { libraryCoverUrl } from "../audio/playQueue";
import { listeningDataKey, listeningOptionsKey, useListeningExclusion } from "../audio/sharedListening";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { useLibraryFormat } from "./libraryBrowse";
import { useDiscoverySettings } from "./DiscoverySettings";
import { SettingsLink } from "./SettingsLink";
import { LibraryCover } from "./LibraryNotice";
import { usePlayer, usePlayerClock } from "./Player";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Loading } from "./ui/QueryState";

function CurrentTrack() {
  const p = usePlayer();
  const { time, duration } = usePlayerClock();
  const t = useT();
  if (!p.current?.libraryId) return null;
  return <div className="card flex items-center gap-3 p-3">
    <Button iconOnly icon={p.playing ? Pause : Play} label={t(p.playing ? "player.pause" : "player.play")} onClick={p.toggle} />
    <button className="min-w-0 flex-1 truncate text-left hover:underline" onClick={p.openDetails}>{p.current.title} · {p.current.album}</button>
    <span className="text-xs tabular-nums">{formatDuration(time)} / {formatDuration(duration || p.current.duration)}</span>
  </div>;
}

type Props = {
  open: (album: LibraryAlbum) => void;
  play: (album: LibraryAlbum, append?: boolean, track?: number) => void;
  browse: (filters: LibraryFilters) => void;
  rows: React.RefObject<Record<string, number>>;
  scroll?: number;
};

export function LibraryHome({ open, play, browse, scroll, rows }: Props) {
  const t = useT();
  const [prefs] = useDiscoverySettings();
  const { preferred } = useLibraryFormat();
  const [offset, setOffset] = useState<number>();
  const p = usePlayer();
  const { favorites } = useLibraryListening();
  const excluded = useListeningExclusion();
  const { id: listener } = useListeners();
  const options = useQuery({ queryKey: [...listeningOptionsKey, listener], queryFn: () => api.libraryListeningOptions(listener), enabled: !!listener && !excluded });
  const personal = !excluded && options.data?.enabled && ["resume", "forgotten", "unplayed"].some(
    key => !prefs.hidden.some(k => k === key));
  const stats = useQuery({
    queryKey: [...listeningDataKey, listener, 30, 0],
    queryFn: ({ signal }) => api.libraryListening(30, 0, signal, listener), enabled: !!personal,
  });
  const history = personal ? stats.data : undefined;
  const query = (page: number) => ({
    queryKey: ["library", "discovery", page, preferred],
    queryFn: ({ signal }: { signal: AbortSignal }) => api.libraryDiscovery(page, signal, preferred),
  });
  const home = useQuery(query(0));
  const arrivals = useQuery({ ...query(offset ?? 0), enabled: offset !== undefined });
  const data = home.data;
  const restored = useRef(false);
  const root = useRef<HTMLDivElement>(null);
  const ready = !!data && (excluded || !options.isPending) && (!personal || !stats.isPending);
  useEffect(() => {
    if (!ready || restored.current) return;
    for (const row of root.current?.querySelectorAll<HTMLElement>("[data-shelf]") ?? []) {
      row.scrollLeft = rows.current[row.dataset.shelf!] ?? 0;
    }
    if (scroll === undefined) { restored.current = true; return; }
    const frame = requestAnimationFrame(() => { window.scrollTo(0, scroll); restored.current = true; });
    return () => cancelAnimationFrame(frame);
  }, [ready, scroll, rows]);
  if (home.error) return <Alert tone="error">{home.error.message}</Alert>;
  if (!data) return <Loading />;
  const byId = new Map(data.albums.map(a => [a.id, a]));
  const album = byId.get(data.featured ?? -1);
  if (!album) return <p>{t("library.empty")}</p>;
  const pool = data.sample.flatMap(id => byId.get(id)?.available ? [byId.get(id)!] : []);
  function cards(items: LibraryAlbum[], resume = false) {
    return items.map(a => {
      const track = resume ? history?.unfinished_albums.find(row => row.album_id === a.id) : undefined;
      return <article className="discovery-tile" key={a.id}>
        <button type="button" className="library-album-link block w-full text-left" onClick={() => open(a)}>
          <LibraryCover album={a} />
          <strong className="mt-2 block truncate" title={a.title}>{a.title}</strong>
          <span className="block truncate text-xs opacity-80">{a.artist}</span>
        </button>
        <Button size="sm" icon={Play} disabled={!a.available} onClick={() => play(a, false, track?.track_id)}
          aria-label={t("player.play") + " " + a.title}>{track ? track.completed + " / " + track.total : t("player.play")}</Button>
      </article>;
    });
  }
  const cover = <LibraryCover key={album.id} album={album} />;
  return <div ref={root} className="discovery" data-testid="library-home">
    <section className="discovery-hero card">
      {album.available && album.cover && <img className="discovery-halo" alt="" src={libraryCoverUrl(album.id)} />}
      <button className="discovery-cover" aria-label={album.title} onClick={() => open(album)}>{cover}</button>
      <div className="min-w-0">
        <p className="discovery-label">{t("discover.featured")}</p>
        <h2><button className="text-left hover:underline" onClick={() => open(album)}>{album.title}</button></h2>
        <p className="text-lg">{album.artist}</p>
        <p className="mt-2 text-xs opacity-80">{t("count.track", { n: album.track_count })} · {album.variants?.map(v => v.codec).join(" · ") || album.formats.join(" · ")}</p>
        <div className="mt-5 flex flex-wrap gap-2">
          <Button icon={Play} variant="primary" disabled={!album.available} onClick={() => play(album)}>{t("player.play")}</Button>
          <Button icon={ListEnd} disabled={!album.available} onClick={() => play(album, true)}>{t("player.appendQueue")}</Button>
          <Button icon={Shuffle} disabled={!pool.length} onClick={() => {
            play(pool[Math.floor(Math.random() * pool.length)]!);
            void home.refetch();
          }}>{t("discover.shuffle")}</Button>
        </div>
      </div>
    </section>
    <SettingsLink className="justify-self-end text-sm" search={{ tab: "library", section: "home" }}>{t("settingsNav.home")}</SettingsLink>
    {personal && stats.error && <Alert tone="error">{stats.error.message}</Alert>}
    {prefs.order.map(key => {
      if (prefs.hidden.includes(key)) return null;
      const rowProps = {
        className: "discovery-row", "data-shelf": key,
        onScroll: (e: React.UIEvent<HTMLDivElement>) => { rows.current[key] = e.currentTarget.scrollLeft; },
      };
      const title = t(`discover.${key}`);
      const section = (items: React.ReactNode, shared = false) => <section key={key} aria-label={title}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">{title}</h2>
          {key === "recent" && data.more && <Button size="sm" onClick={() => setOffset(0)}>{t("discover.all")}</Button>}
          {shared && <small>{options.data!.retention_days ? t("discover.period", { n: options.data!.retention_days }) : t("discover.forever")}</small>}
        </div>{items}
      </section>;
      if (key === "genres") return data.genres.length ? section(<div className="discovery-genres">
        {data.genres.map(g => <button key={g.name} className="card" onClick={() => browse({ genre: [g.name] })}>
          <span className="discovery-mosaic">{g.ids.map(id => <LibraryCover key={id} album={byId.get(id)!} />)}</span>
          <strong>{g.name}</strong>
        </button>)}
      </div>) : null;
      if (key === "decades") return Object.keys(data.decades).length ? section(<div className="flex flex-wrap gap-2">
        {Object.entries(data.decades).map(([year, years]) => <Button key={year} onClick={() => browse({ year: years })}>{year}–{Number(year) + 9}</Button>)}
      </div>) : null;
      if (key === "favorites") return favorites.length ? section(<div {...rowProps}>
        {favorites.slice(0, 12).map(item => <button key={item.libraryId} className="card p-3 text-left" onClick={() => p.play(item)}>
          <Play size={16} aria-hidden /><strong className="mt-2 block truncate">{item.title}</strong><span className="block truncate">{item.artist}</span>
        </button>)}
      </div>) : null;
      const shared = key !== "recent" && key !== "hires";
      const items = shared ? history?.[key] ?? [] : data[key].map(id => byId.get(id)!);
      const current = key === "resume" && !!p.current?.libraryId;
      return items.length || current ? section(<>
        {current && <CurrentTrack />}
        {items.length > 0 && <div {...rowProps}>{cards(items, key === "resume")}</div>}
      </>, shared && !!items.length) : null;
    })}
    {offset !== undefined && <Dialog open size="lg" title={t("discover.recent")} onClose={() => setOffset(undefined)}
      footer={<><Button disabled={!offset} onClick={() => setOffset(offset - 12)}>{t("tools.previousPage")}</Button>
        <Button disabled={!arrivals.data?.more} onClick={() => setOffset(offset + 12)}>{t("tools.nextPage")}</Button>
        <Button onClick={() => setOffset(undefined)}>{t("common.close")}</Button></>}>
      {arrivals.error && <Alert tone="error">{arrivals.error.message}</Alert>}
      <div className="discovery-genres">{cards(arrivals.data?.recent.map(id => arrivals.data!.albums.find(a => a.id === id)!) ?? [])}</div>
    </Dialog>}
  </div>;
}
