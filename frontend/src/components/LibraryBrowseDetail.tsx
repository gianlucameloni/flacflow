import { PublicationDetails } from "./PublicationDetails";
import { LibraryEditions, useAlbumEditions } from "./LibraryEditions";
import { audioQuality, trackQuality } from "./libraryQuality";
import { LibraryMissing } from "./LibraryMissing";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useRouter, useRouterState } from "@tanstack/react-router";
import { ArrowLeft, Disc3, FolderOpen, Info, ListEnd, ListMusic, ListStart, Pause, Play, Radio, Tags } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbumTrack } from "../api/types";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { LibraryAlbumMetadata, LibraryFiles, LibraryTrackPanel } from "./LibraryAlbumMetadata";
import { LibraryCover } from "./LibraryNotice";
import { albumGenres, albumTags, position } from "./libraryAlbumTags";
import { libraryParams, libraryPlayTrack, useLibraryFormat } from "./libraryBrowse";
import { SimilarMusic } from "./SimilarMusic";
import { usePlayer } from "./Player";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import "./libraryAlbum.css";
import "./libraryControls.css";
import { Loading } from "./ui/QueryState";
import { Tabs, TabPanel } from "./ui/Tabs";

const tabs = { tracks: ListMusic, metadata: Tags, files: FolderOpen, similar: Radio };
type Tab = keyof typeof tabs;
const duration = (tracks: LibraryAlbumTrack[]) => formatDuration(tracks.reduce((n, tr) => n + tr.duration, 0));
const empty: LibraryAlbumTrack[] = [];

function BrowseValue({ value }: { value: string }) {
  return <Link to="/library" state={{ libraryFind: value }} className="hover:underline">{value}</Link>;
}

function Credits({ names }: { names: string[] }) {
  return names.map((value, i) => <Fragment key={i}>{i > 0 && " · "}<BrowseValue value={value} /></Fragment>);
}

export function LibraryBrowseDetail({ albumId, tab, trackId }: { albumId: number; tab: Tab; trackId?: number }) {
  const t = useT();
  const router = useRouter();
  const navigate = useNavigate();
  const origin = useRouterState({ select: s => s.location.state.libraryOrigin });
  const { preferred } = useLibraryFormat();
  const { query = { preferred_format: preferred }, filtered = false } = origin ?? {};
  const [override, setOverride] = useState<string>();
  const player = usePlayer();
  const [matchesOnly, setMatchesOnly] = useState(false);
  const [cover, setCover] = useState(false);
  const previous = useRef<HTMLElement | null>(null);
  const detail = useQuery({
    queryKey: ["library", "detail", albumId, query, override],
    queryFn: ({ signal }) => api.libraryBrowseAlbum(albumId, libraryParams(override ? { ...query, preferred_format: override } : query), signal),
    retry: false,
  });
  const a = detail.data?.album;
  const tracks = detail.data?.tracks ?? empty;
  const quality = detail.data?.quality;
  const current = a && quality?.[a.id];
  const summary = a?.variants?.length ? [] : current?.codec ? [current.codec, audioQuality(current)] : a?.formats ?? [];
  const editions = useAlbumEditions(albumId, a?.variants);
  const inspectFiles = tab === "metadata" || tab === "files" || trackId !== undefined;
  const metadata = useQuery({
    queryKey: ["library", "metadata", albumId],
    queryFn: ({ signal }) => api.libraryMetadata(albumId, signal),
    enabled: !!a && inspectFiles,
    retry: false, gcTime: 0, refetchOnWindowFocus: false, staleTime: 30000,
  });
  const data = useMemo(() => albumTags(tracks, metadata.data ?? (metadata.isError ?
    { tags: {}, extras: [], album_fields: [] } : undefined)), [tracks, metadata.data, metadata.isError]);
  const selected = data.rows.find(r => r.tr.id === trackId);
  const available = tracks.filter(tr => tr.available || tr.playback?.available);
  const playItem = (tr: LibraryAlbumTrack) => libraryPlayTrack(tr.playback ?? tr, tr.playback?.album ?? detail.data!.album);
  const playingCopy = tracks.find(tr => tr.playback)?.playback?.album.id ?? a?.id;
  const matched = available.filter(tr => tr.matched);
  const subset = filtered && tracks.some(tr => !tr.matched);
  const queueItems = a ? (subset ? matched : available).map(playItem) : [];
  const warnings = data.fields.filter(f => f.warning).length;
  const discs = new Map<number, LibraryAlbumTrack[]>();
  for (const tr of tracks) {
    if (subset && matchesOnly && !tr.matched) continue;
    const disc = tr.disc ?? 1;
    if (!discs.has(disc)) discs.set(disc, []);
    discs.get(disc)!.push(tr);
  }
  useEffect(() => { window.scrollTo(0, 0); }, [albumId]);
  useEffect(() => {
    if (!trackId && previous.current?.isConnected) {
      previous.current.focus({ preventScroll: true });
      previous.current.scrollIntoView({ block: "nearest" });
      previous.current = null;
    }
  }, [trackId]);
  function show(next: Tab, track?: number, id = albumId) {
    void navigate({ to: "/library/album/$albumId", params: { albumId: String(id) }, replace: true,
      search: { tab: next === "tracks" ? undefined : next, track }, state: { libraryOrigin: origin }, resetScroll: false });
  }
  function inspect(id?: number) {
    if (!trackId && document.activeElement instanceof HTMLElement) previous.current = document.activeElement;
    show(tab, id);
  }
  function play(list: LibraryAlbumTrack[], id?: number) {
    if (!a) return;
    const queue = list.map(playItem);
    const first = id === undefined ? queue[0] : queue[list.findIndex(tr => tr.id === id)];
    if (first) player.play(first, queue, 0);
  }
  const back = <Button data-testid="library-back" size="sm" variant="ghost" icon={ArrowLeft}
    onClick={() => origin && router.history.canGoBack() ? router.history.back() : void navigate({ to: "/library" })}>
    {t("nav.library")}</Button>;
  if (!a) return <>{back}{detail.error ? <Alert tone="error">{detail.error.message}</Alert> : <Loading />}</>;
  const first = tracks[0]?.tags;
  const names = first?.ALBUMARTIST ?? first?.ARTIST;
  const artists = names?.join(" · ") === a.artist ? names : [a.artist];
  const genres = albumGenres(data.rows);
  const controls = <LibraryEditions key={a.id} data={editions} open={(id) => {
    setMatchesOnly(false);
    setOverride("");
    void navigate({ to: "/library/album/$albumId", params: { albumId: String(id) }, replace: true,
      search: {}, state: { libraryOrigin: { query: { preferred_format: "" }, filtered: false } }, resetScroll: false });
  }} />;
  const fields = ["DATE", "LABEL", "CATALOGNUMBER", "MEDIA", "RELEASECOUNTRY", "EDITION"] as const;
  return <article className="record-page" data-testid="library-detail">
    <div className="mb-4 flex flex-wrap items-center gap-2">{back}<span className="record-muted">{a.artist}</span>
      {a.available && <Link className="link text-sm" to="/tools/folder-check" state={{ checkFolder: a.folder }}>{t("cons.title")}</Link>}
    </div>
    <div className="record-hero">
      <button className="record-art" disabled={!a.cover || !a.available} onClick={() => setCover(true)} aria-label={t("library.art")}>
        <LibraryCover album={a} />
      </button>
      <div className="record-intro">
        <span className="record-key">{t("common.album")}</span>
        <h1>{a.title}</h1>
        {a.artist && <h2 className="mt-1 text-lg font-semibold sm:text-2xl"><Credits names={artists} /></h2>}
        <dl className="record-facts">
          {fields.map(key => {
            const field = a.publication?.[key];
            if (field?.status !== "complete" || !field.value) return null;
            return <div key={key}><dt>{t(`record.fact.${key}`)}</dt><dd><BrowseValue value={field.value} /></dd></div>;
          })}
          {a.provider && <div><dt>{t("record.source")}</dt><dd>{a.provider}</dd></div>}
          {!!genres.length && <div><dt>{t("record.genres")}</dt><dd>
            {genres.map(([value, n], i) => <Fragment key={value}>
              {i > 0 && " · "}<BrowseValue value={value} />
              {n < tracks.length && <small className="record-muted"> ({n}/{tracks.length})</small>}
            </Fragment>)}
          </dd></div>}
        </dl>
        <p className="record-muted mt-1">{[t("count.track", { n: tracks.length }), duration(tracks), ...summary].filter(Boolean).join(" · ")}</p>
      </div>
      <div className="record-actions">
        {subset && <Button icon={Play} variant="primary" disabled={!matched.length} onClick={() => play(matched)}>{t("library.playMatches")}</Button>}
        <Button icon={Play} variant={subset ? "secondary" : "primary"} disabled={!available.length}
          onClick={() => play(available)}>{t("library.play")}</Button>
        <Button icon={ListEnd} disabled={!queueItems.length} onClick={() => player.append(queueItems)}>{t("player.appendQueue")}</Button>
        <Button icon={ListStart} disabled={!queueItems.length} onClick={() => player.playNext(queueItems)}>{t("player.playNext")}</Button>
        {tracks.some(tr => !tr.available) && <LibraryMissing scope="albums" ids={[a.id]}
          onRemoved={() => void navigate({ to: "/library", replace: true })} />}
        {!editions.secondary && controls}
        {!!a.variants?.length && <div className="record-copies" role="group" aria-label={t("library.copies")}>
          <span className="record-muted basis-full">{t("library.copies")}</span>
          {a.variants.map(v => {
            const partial = v.tracks && v.tracks < a.track_count;
            const count = partial ? `${v.tracks}/${a.track_count}` : "";
            return <Button key={v.id} aria-pressed={playingCopy === v.id} onClick={() => {
              setOverride(v.codec);
              show(tab, undefined, partial && query.preferred_format !== "" ? a.id : v.id);
            }}>
              {[v.codec, audioQuality(quality?.[v.id]), count].filter(Boolean).join(" · ")}
            </Button>;
          })}
        </div>}
      </div>
    </div>
    {cover && <Dialog open size="lg" title={a.title} onClose={() => setCover(false)}>
      <img className="mx-auto max-h-[72dvh] object-contain" src={`api/library/albums/${a.id}/cover?size=1024`} alt={a.title} />
    </Dialog>}
    <Tabs idPrefix="record" className="record-tabs" label={t("common.album")} value={tab}
      onChange={next => show(next)} items={(Object.keys(tabs) as Tab[]).map(name => {
        const Icon = tabs[name];
        return { value: name, testId: `record-${name}`, label: <>
          <Icon size={17} aria-hidden />{t(`record.${name}`)}
          {name === "metadata" && !!warnings && <span className="record-warn">{warnings}</span>}
        </> };
      })} />
    <div hidden={tab !== "similar"} role="tabpanel" id="record-panel-similar" aria-labelledby="record-tab-similar">
      <SimilarMusic key={a.id} kind="album" artist={a.artist} album={a.title}
        load={(signal, lastfm) => api.similarAlbums(a.id, signal, lastfm)} />
    </div>
    <TabPanel idPrefix="record" value={tab} active={tab !== "similar"}>
    {tracks.length > available.length && <Alert tone="warn">{t("library.missing")}</Alert>}
    {inspectFiles && metadata.isFetching && <Loading />}
    {inspectFiles && metadata.error && <Alert tone="error">{metadata.error.message}</Alert>}
    {tab !== "tracks" && data.rows.some(r => r.partial) && <Alert tone="warn">{t("record.partial")}</Alert>}
    {trackId && !selected && <Alert tone="warn">{t("be.library.track_unavailable")}</Alert>}
    <div className={selected ? "record-layout record-split" : "record-layout"}>
      <section className="min-w-0">
        {tab === "tracks" && <>
          {subset && <label className="mb-3 flex flex-wrap gap-2">
            <input type="checkbox" checked={matchesOnly} onChange={e => setMatchesOnly(e.target.checked)} />
            {t("library.showMatches")} · {t("library.matchCount", { n: a.matched_tracks, total: tracks.length })}
          </label>}
          {[...discs].map(([disc, list]) => <section key={disc}>
            {discs.size > 1 && <h3 className="flex items-center gap-2"><Disc3 size={17} aria-hidden />
              {t("record.disc", { n: disc })} <span className="record-muted">{duration(list)}</span></h3>}
            <ol>{list.map(tr => {
              const active = player.current?.id === -(tr.playback?.id ?? tr.id);
              const playable = tr.playback?.available ?? tr.available;
              return <li key={tr.id} className="record-row" data-current={active} data-open={tr.id === trackId}>
                <div className="record-line">
                  <span className="record-muted tabular-nums">{tr.track ?? "–"}</span>
                  <Button iconOnly size="sm" variant="ghost" icon={active && player.playing ? Pause : Play}
                    label={active && player.playing ? t("player.pause") : t("library.playTrack", { title: tr.title })}
                    disabled={!playable} onClick={() => active ? player.toggle() : play(subset && matchesOnly ? matched : available, tr.id)} />
                  <div className="record-title">
                    <button className="block max-w-full text-left hover:underline" onClick={() => inspect(tr.id)}>{tr.title}</button>
                    {tr.artist && tr.artist !== a.artist && <span className="record-muted block">
                      <Credits names={tr.tags.ARTIST ?? [tr.artist]} />
                    </span>}
                    {subset && tr.matched && <Badge tone="info">{t("library.match")}</Badge>}
                    {!playable && <Badge tone="warn" className="whitespace-normal">{tr.issue ? t(`library.issue.${tr.issue}`) : t("library.offline")}</Badge>}
                  </div>
                  <span className="record-format record-muted">{trackQuality(tr.playback ?? tr, true)}</span>
                  <span className="tabular-nums">{formatDuration(tr.duration)}</span>
                  <Button iconOnly size="sm" icon={Info} variant="ghost" label={t("norm.inspect", { n: position(tr) })} onClick={() => inspect(tr.id)} />
                  {playable && <>
                    <Button icon={ListStart} size="sm" variant="ghost" iconOnly label={t("player.playNextTrack", { title: tr.title })}
                      onClick={() => player.playNext([playItem(tr)])} />
                    <Button icon={ListEnd} size="sm" variant="ghost" iconOnly label={t("player.appendTrack", { title: tr.title })}
                      onClick={() => player.append([playItem(tr)])} />
                  </>}
                </div>
              </li>;
            })}</ol>
          </section>)}
        </>}
        {tab === "metadata" && <PublicationDetails indexed={a.publication} />}
        {tab === "metadata" && !metadata.isPending && <LibraryAlbumMetadata data={data} inspect={inspect} />}
        {tab === "files" && editions.secondary && controls}
        {tab === "files" && <LibraryFiles data={data} album={a} extras={metadata.data?.extras ?? []} inspect={inspect} />}
      </section>
      {selected && <LibraryTrackPanel row={selected} data={data} inspect={inspect} />}
    </div>
    </TabPanel>
  </article>;
}
