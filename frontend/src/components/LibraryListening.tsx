import { useListeners } from "../audio/listeners";
import { HistoryDuration, useOptionalNumber } from "./OptionalNumber";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, History, Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { ListeningDashboard, ListeningEvent, ListeningOptions, ListeningSummary, ListeningTrack } from "../api/types";
import { libraryAudioUrl } from "../audio/playQueue";
import {
  listeningDataKey, listeningOptionsKey, setBrowserExcluded, useListeningExclusion,
} from "../audio/sharedListening";
import { fmtDateTime, fmtNumber, type MessageKey, useT } from "../i18n";
import { usePlayer } from "./Player";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { NavItem } from "./ui/NavItem";
import { Dialog } from "./ui/Dialog";

const tabs = {
  overview: "listening.overview", recent: "listening.recent", discover: "listening.discover", privacy: "listening.privacy",
} as const;
const muted = "text-sm text-zinc-500 dark:text-zinc-400";

export function LibraryListening({ nav }: { nav?: boolean }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return <>
    {nav ? <NavItem icon={History} onClick={() => setOpen(true)}>{t("listening.title")}</NavItem>
      : <Button size="sm" icon={History} onClick={() => setOpen(true)}>{t("listening.title")}</Button>}
    {open && <ListeningPanel close={() => setOpen(false)} />}
  </>;
}

function Time({ seconds }: { seconds: number }) {
  const t = useT();
  return <>{t("listening.minutes", { n: fmtNumber(seconds / 60, 1) })}</>;
}

function HistoryOff({ openPrivacy }: { openPrivacy: () => void }) {
  const t = useT();
  return <Alert>
    <span>{t("listening.off")}</span>{" "}
    <button type="button" className="font-medium underline underline-offset-2" onClick={openPrivacy}>{t("listening.openPrivacy")}</button>
  </Alert>;
}

export function ListeningPrivacy() {
  const { id } = useListeners();
  return <ListeningPanel key={id} initialTab="privacy" />;
}

function ListeningPanel({ close, initialTab = "overview" }: { close?: () => void; initialTab?: keyof typeof tabs }) {
  const t = useT();
  const qc = useQueryClient();
  const [tab, setTab] = useState(initialTab);
  const [period, setPeriod] = useState(30);
  const [page, setPage] = useState(0);
  const [remove, setRemove] = useState<string>();
  const [retention, setRetention] = useState<number>();
  const [localError, setLocalError] = useState(false);
  const excluded = useListeningExclusion();
  const { id: listener } = useListeners();
  const options = useQuery({ queryKey: [...listeningOptionsKey, listener], queryFn: () => api.libraryListeningOptions(listener), enabled: !!listener });
  const stats = useQuery({
    queryKey: [...listeningDataKey, listener, period, page],
    queryFn: ({ signal }) => api.libraryListening(period, page, signal, listener),
    enabled: tab !== "privacy" && !!options.data?.started_at,
  });
  const devices = useQuery({
    queryKey: ["subsonic-settings"], queryFn: api.subsonicSettings, enabled: tab === "privacy",
  });
  const apply = useMutation({
    meta: { inline: true },
    mutationFn: (run: () => Promise<ListeningOptions | void>) => run(),
    onSuccess: async (current) => {
      if (current) qc.setQueryData([...listeningOptionsKey, listener], current);
      else {
        setPage(0);
        await qc.invalidateQueries({ queryKey: listeningOptionsKey });
      }
      setRemove(undefined);
      setRetention(undefined);
      await qc.invalidateQueries({ queryKey: listeningDataKey });
    },
  });
  const config = options.data;
  const duration = useOptionalNumber(config?.retention_days ?? 0, 90, 365);
  const setOptions = (enabled: boolean, retention_days: number) => {
    apply.mutate(() => api.configureLibraryListening({ enabled, retention_days }, listener));
  };
  const confirmation = remove !== undefined || retention !== undefined;
  const changeTab = (next: keyof typeof tabs) => {
    setTab(next);
    if (next !== "recent") setPage(0);
  };
  const content = <>
    {(options.error || stats.error || (!confirmation && apply.error)) && <Alert tone="error">
      {(options.error ?? stats.error ?? apply.error)?.message}
    </Alert>}
    {!options.error && (options.isPending || (config?.started_at && stats.isPending && tab !== "privacy"))
      && <p role="status">{t("common.loading")}</p>}
    {config && !config.enabled && tab !== "privacy" && <HistoryOff openPrivacy={() => changeTab("privacy")} />}
    {tab === "overview" && stats.data && <>
      <PeriodOverview data={stats.data} period={period} setPeriod={setPeriod} />
    </>}
    {tab === "recent" && stats.data && <>
      {stats.data.history.length ? <ul className="divide-y divide-zinc-500/25">
        {stats.data.history.map((entry) => <TrackRow key={entry.id} track={entry} available={entry.available}
          source={entry.source} sourceFormat={entry.source_format}
          detail={[
            fmtDateTime(new Date(entry.played_at).toISOString()),
            entry.seconds !== null && t("listening.minutes", { n: fmtNumber(entry.seconds / 60, 1) }),
            entry.coverage !== null && t("listening.coverage", { n: Math.round(entry.coverage * 100) }),
          ].filter(Boolean).join(" · ")}>
          <Button size="sm" icon={Trash2} iconOnly label={t("listening.removeEntry", { title: entry.title })}
            onClick={() => { apply.reset(); setRemove(entry.id); }} />
        </TrackRow>)}
      </ul> : <p className={muted}>{t("listening.empty")}</p>}
      {stats.data.history.some(entry => entry.source === "subsonic") &&
        <p className={muted}>{t("listening.subsonicTime")}</p>}
      {(page > 0 || stats.data.more) && <div className="flex justify-center gap-2">
        <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>{t("tools.previousPage")}</Button>
        <Button size="sm" disabled={!stats.data.more} onClick={() => setPage(page + 1)}>{t("tools.nextPage")}</Button>
      </div>}
    </>}
    {tab === "discover" && stats.data && <div className="grid gap-3 sm:grid-cols-2">
      <TrackGroup title="listening.unheard" tracks={stats.data.unheard} />
      <TrackGroup title="listening.rediscover" tracks={stats.data.rediscover} />
      <TrackGroup title="listening.oldFavorites" tracks={stats.data.old_favorites} />
      <TrackGroup title="listening.unfinishedAlbums" tracks={stats.data.unfinished_albums}
        detail={(row) => t("listening.albumProgress", { n: row.completed, total: row.total })} />
      <TrackGroup title="listening.unfinishedTracks" tracks={stats.data.unfinished} />
      <p className={`sm:col-span-2 ${muted}`}>{t("listening.discoveryHelp")}</p>
    </div>}
    {tab === "privacy" && config && <div className="space-y-3">
      <p className={muted}>{t("listening.help")}</p>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={config.enabled} disabled={apply.isPending}
          onChange={(event) => setOptions(event.target.checked, config.retention_days)} />
        {t("listening.enable")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={excluded} onChange={(e) => setLocalError(!setBrowserExcluded(e.target.checked))} />
        {t("listening.excludeBrowser")}
      </label>
      {localError && <Alert tone="error">{t("player.collectionStorageError")}</Alert>}
      <form className="space-y-2" onSubmit={event => {
        event.preventDefault();
        if (!duration.valid || !duration.dirty || apply.isPending) return;
        if (duration.shorter) {
          apply.reset();
          setRetention(duration.value);
        } else setOptions(config.enabled, duration.value);
      }}>
        <HistoryDuration control={duration} label={t("listening.retention")} defaultValue={0} id="listening-retention" busy={apply.isPending} />
        <Button type="submit" size="sm" disabled={apply.isPending || !duration.valid || !duration.dirty}>{t("common.save")}</Button>
      </form>
      {devices.error && <Alert tone="error">{devices.error.message}</Alert>}
      {devices.data?.devices.some(d => (d.profile_id ?? 1) === listener) && <fieldset className="space-y-2 border-y border-zinc-500/25 py-3">
        <legend className="text-sm font-semibold">{t("listening.excludeDevices")}</legend>
        {devices.data.devices.filter(d => (d.profile_id ?? 1) === listener).map((device) => <label key={device.username} className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={config.excluded_devices.includes(device.username)} disabled={apply.isPending}
            onChange={(e) => {
              const next = e.target.checked;
              apply.mutate(() => api.excludeListeningDevice(device.username, next, listener));
            }} />
          {device.name}
        </label>)}
      </fieldset>}
      <div className="border-t border-zinc-500/25 pt-3">
        <Button variant="danger-ghost" size="sm" disabled={!config.started_at} onClick={() => { apply.reset(); setRemove(""); }}>
          {t("listening.clear")}
        </Button>
      </div>
    </div>}
    {confirmation && <Dialog open destructive busy={apply.isPending}
      title={retention !== undefined ? t("listening.retentionConfirm", { n: retention })
        : t(remove ? "listening.removeConfirm" : "listening.clearConfirm")}
      onClose={() => { setRemove(undefined); setRetention(undefined); }}
      footer={<>
        <Button onClick={() => { setRemove(undefined); setRetention(undefined); }} disabled={apply.isPending}>{t("common.cancel")}</Button>
        <Button variant="danger" disabled={apply.isPending} onClick={() => {
          if (retention !== undefined && config) setOptions(config.enabled, retention);
          else apply.mutate(() => api.clearLibraryListening(remove || undefined, listener));
        }}>{t("common.remove")}</Button>
      </>}>
      {apply.error && <Alert tone="error">{apply.error.message}</Alert>}
    </Dialog>}
  </>;
  if (!close) return content;
  return <Dialog open size="lg" title={t("listening.title")} onClose={close}
    footer={<Button onClick={close}>{t("common.close")}</Button>}>
    <nav className="flex flex-wrap gap-2" aria-label={t("listening.title")}>
      {Object.entries(tabs).map(([key, label]) => <Button key={key} size="sm" aria-pressed={tab === key}
        variant={tab === key ? "primary" : "secondary"} onClick={() => changeTab(key as keyof typeof tabs)}>
        {t(label)}
      </Button>)}
    </nav>
    {content}
  </Dialog>;
}

function Overview({ data }: { data: ListeningDashboard }) {
  const t = useT();
  if (!data.plays) return <>
    <p className={muted}>{t("listening.empty")}</p>
    {!!data.calendar.length && <Calendar data={data} />}
  </>;
  const dates = new Intl.DateTimeFormat(t.lang, { month: "short", day: "numeric", timeZone: "UTC" });
  const days = new Intl.DateTimeFormat(t.lang, { weekday: "short", timeZone: "UTC" });
  return <>
    <dl className="grid gap-2 sm:grid-cols-3">
      <div className="card p-3"><dt>{t("listening.plays")}</dt><dd className="text-xl">{fmtNumber(data.plays)}</dd></div>
      <div className="card p-3"><dt>{t("listening.measuredTime")}</dt><dd className="text-xl"><Time seconds={data.seconds} /></dd>
        {data.unknown > 0 && <dd className={muted}>{t("listening.notMeasured", { n: data.unknown })}</dd>}
      </div>
      <div className="card p-3"><dt>{t("listening.complete")}</dt><dd className="text-xl">{fmtNumber(data.completed)}</dd></div>
    </dl>
    <div className="grid gap-3 md:grid-cols-3">
      <TopTable title="listening.topArtists" rows={data.artists} />
      <TopTable title="listening.topAlbums" rows={data.albums} />
      <TopTable title="listening.topTracks" rows={data.tracks} />
    </div>
    {data.indexed > 0 && <p>{t("discover.explored", { n: fmtNumber(100 * data.explored / data.indexed, 1) })}</p>}
    <Calendar data={data} />
    {!!data.genres?.length && <section className="card p-3">
      <h3 className="text-sm font-semibold">{t("discover.change")}</h3>
      {data.genres.map(row => <div key={row.name} className="flex justify-between gap-2 text-sm">
        <span className="break-all">{row.name}</span><span className="shrink-0 tabular-nums">{row.before} → {row.after}</span>
      </div>)}
    </section>}
    <Bars title="listening.trend" rows={data.trend} label={(key) => dates.format(new Date(key))} />
    <div className="grid gap-3 md:grid-cols-2">
      <Bars title="listening.hours" rows={data.hours} label={(key) => `${key.padStart(2, "0")}:00`} />
      <Bars title="listening.weekdays" rows={data.weekdays} label={(key) => days.format(Date.UTC(2024, 0, 1 + Number(key)))} />
    </div>
  </>;
}

function TopTable({ title, rows }: { title: MessageKey; rows: ListeningSummary[] }) {
  const t = useT();
  return <section className="card min-w-0 p-3">
    <h3 className="mb-1 text-sm font-semibold">{t(title)}</h3>
    <ol className="divide-y divide-zinc-500/25 text-sm">
      {rows.map((row, i) => <li key={i} className="py-1">
        <b className="break-words font-medium">{row.title || t("listening.unknownArtist")}</b>
        <p className={muted}>
          {[row.subtitle, t("listening.playCount", { n: row.plays }),
            row.plays > row.unknown && t("listening.minutes", { n: fmtNumber(row.seconds / 60, 1) }),
          ].filter(Boolean).join(" · ")}
        </p>
      </li>)}
    </ol>
  </section>;
}

function Bars({ title, rows, label }: { title: MessageKey; rows: ListeningSummary[]; label: (key: string) => string }) {
  const t = useT();
  const max = Math.max(1, ...rows.map(({ plays }) => plays));
  return <details className="card p-3">
    <summary className="cursor-pointer text-sm font-semibold">{t(title)}</summary>
    <ul className="mt-2 max-h-56 space-y-1 overflow-y-auto pe-1">
      {rows.map((row) => <li key={row.title} className="flex items-center gap-2 text-xs">
        <span className="w-16 shrink-0">{label(row.title)}</span>
        <meter className="h-3 flex-1" aria-label={t("listening.playCount", { n: row.plays })} value={row.plays} max={max} />
        <span className="min-w-16 text-right tabular-nums">{fmtNumber(row.plays)} · <Time seconds={row.seconds} /></span>
      </li>)}
    </ul>
  </details>;
}

function TrackGroup<T extends ListeningTrack>({ title, tracks, detail }: {
  title: MessageKey; tracks: T[]; detail?: (track: T) => string;
}) {
  const t = useT();
  return <section className="card min-w-0 p-3">
    <h3 className="mb-1 text-sm font-semibold">{t(title)}</h3>
    {tracks.length ? <ul className="divide-y divide-zinc-500/25">
      {tracks.map((track) => <TrackRow key={track.track_id} track={track} detail={detail?.(track)} />)}
    </ul> : <p className={muted}>{t("listening.empty")}</p>}
  </section>;
}

function TrackRow({ track, detail, source, sourceFormat, available = true, children }: {
  track: ListeningTrack; detail?: string; source?: ListeningEvent["source"]; sourceFormat?: string | null;
  available?: boolean; children?: React.ReactNode;
}) {
  const t = useT();
  const player = usePlayer();
  return <li className="flex items-center gap-2 py-1">
    <div className="min-w-0 flex-1">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
        <span className="min-w-0 break-words">{track.title}</span>
        {source && <Badge>{t(source === "subsonic" ? "listening.sourceSubsonic" : "listening.sourceFlacFlow")}</Badge>}
        {sourceFormat && <Badge>{source === "subsonic" ? t("listening.sourceFormat", { format: sourceFormat }) : sourceFormat}</Badge>}
      </p>
      <p className={muted}>{[track.artist, track.album, detail].filter(Boolean).join(" · ")}</p>
    </div>
    <Button size="sm" icon={Play} iconOnly label={t("player.queuePlay", { title: track.title })} disabled={!available}
      onClick={() => {
        player.prepareAudio();
        player.playNow([{
          id: -track.track_id, libraryId: track.track_id, albumId: track.album_id,
          title: track.title, artist: track.artist, album: track.album, duration: track.duration, audioUrl: libraryAudioUrl(track.track_id),
        }]);
      }} />
    {children}
  </li>;
}


function PeriodOverview({ data, period, setPeriod }: {
  data: ListeningDashboard; period: number; setPeriod: (period: number) => void;
}) {
  const t = useT();
  return <>
      <label className="flex items-center gap-2 text-sm">{t("listening.period")}
        <select className="select" value={period} onChange={(e) => setPeriod(Number(e.target.value))}>
          {[7, 30, 90, 365].map((days) => <option key={days} value={days}>{t("listening.lastDays", { n: days })}</option>)}
        </select>
      </label>
      <Overview data={data} />
  </>;
}

export function ListeningStats() {
  const [privacyOpen, setPrivacyOpen] = useState(false);
  const t = useT();
  const [period, setPeriod] = useState(30);
  const excluded = useListeningExclusion();
  const { id: listener } = useListeners();
  const options = useQuery({ queryKey: [...listeningOptionsKey, listener], queryFn: () => api.libraryListeningOptions(listener), enabled: !!listener });
  const enabled = !!options.data?.enabled && !excluded;
  const stats = useQuery({
    queryKey: [...listeningDataKey, listener, period, 0],
    queryFn: ({ signal }) => api.libraryListening(period, 0, signal, listener), enabled,
  });
  const error = options.error ?? stats.error;
  return <section className="space-y-4" data-testid="listening-stats">
    <h2 className="text-xl font-semibold">{t("listening.overview")}</h2>
    {error ? <Alert tone="error">{error.message}</Alert> :
      options.isPending || (enabled && stats.isPending) ? <p role="status">{t("common.loading")}</p> :
      enabled && stats.data ? <>
        <p className={muted}>{options.data!.retention_days ? t("discover.period", { n: options.data!.retention_days }) : t("discover.forever")}</p>
        <PeriodOverview data={stats.data} period={period} setPeriod={setPeriod} />
        <TrackGroup title="listening.unfinishedAlbums" tracks={stats.data.unfinished_albums}
          detail={row => t("listening.albumProgress", { n: row.completed, total: row.total })} />
      </> : excluded ? <p>{t("listening.excludeBrowser")}</p> : <HistoryOff openPrivacy={() => setPrivacyOpen(true)} />}
    {privacyOpen && <ListeningPanel key={listener} initialTab="privacy" close={() => setPrivacyOpen(false)} />}
  </section>;
}

// These are calendar dates in the server's zone. UTC arithmetic keeps the browser
// from shifting them by a day when it is in another zone.
function Calendar({ data }: { data: ListeningDashboard }) {
  const t = useT();
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState("");
  const [hovered, setHovered] = useState("");
  const [focused, setFocused] = useState("");
  const today = new Date(data.today);
  const month = (delta: number, day = 1) => new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + delta, day));
  const iso = (date: Date) => date.toISOString().slice(0, 10);
  const last = offset === 0 ? data.today : iso(month(offset + 1, 0));
  const tabStop = focused >= iso(month(offset - 2)) && focused >= data.calendar_start && focused <= last ? focused : last;
  const rows = new Map(data.calendar.map(row => [row.title, row]));
  const peak = Math.max(1, ...data.calendar.map(row => row.plays));
  const heading = new Intl.DateTimeFormat(t.lang, { month: "long", year: "numeric", timeZone: "UTC" });
  const weekday = new Intl.DateTimeFormat(t.lang, { weekday: "short", timeZone: "UTC" });
  const fullDate = new Intl.DateTimeFormat(t.lang, { dateStyle: "long", timeZone: "UTC" });
  const zone = t("listening.zone", { zone: data.timezone });
  return <section className="card p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-semibold">{t("discover.calendar")}</h3>
      <div className="flex items-center gap-2">
        <span className="text-xs" title={zone} aria-label={zone}>{data.timezone}</span>
        <Button iconOnly icon={ChevronLeft} label={t("listening.previousMonth")}
          disabled={iso(month(offset - 2)) <= data.calendar_start} onClick={() => setOffset(offset - 1)} />
        <Button iconOnly icon={ChevronRight} label={t("listening.nextMonth")}
          disabled={offset === 0} onClick={() => setOffset(offset + 1)} />
      </div>
    </div>
    <div className="discovery-calendar">
      {[offset - 2, offset - 1, offset].map(delta => {
        const first = month(delta);
        const count = month(delta + 1, 0).getUTCDate();
        return <div key={iso(first)} className="min-w-0">
          <h4 className="mb-2 text-center font-medium">{heading.format(first)}</h4>
          <div className="listening-month" onPointerLeave={() => setHovered("")}>
            {Array.from({ length: 7 }, (_, i) => <span key={i}>{weekday.format(Date.UTC(2024, 0, i + 1))}</span>)}
            {Array.from({ length: count }, (_, i) => {
              const date = month(delta, i + 1);
              const key = iso(date);
              const row = rows.get(key);
              const label = [fullDate.format(date), t("listening.playCount", { n: row?.plays ?? 0 }),
                row && (row.plays > row.unknown ? t("listening.minutes", { n: fmtNumber(row.seconds / 60, 1) }) : t("listening.unknownTime")),
              ].filter(Boolean).join(" · ");
              return <button key={key} type="button" aria-label={label} disabled={key < data.calendar_start || key > data.today}
                style={{ gridColumnStart: i === 0 ? (first.getUTCDay() + 6) % 7 + 1 : undefined }}
                data-level={row ? Math.ceil(3 * row.plays / peak) : undefined}
                tabIndex={key === tabStop ? 0 : -1}
                onPointerMove={e => { if (e.pointerType === "mouse") setHovered(e.currentTarget.disabled ? "" : key); }}
                onFocus={() => { setHovered(""); setFocused(key); setActive(key); }} onBlur={() => setActive("")}
                onClick={() => { setHovered(""); setActive(key); }} onKeyDown={e => {
                  if (e.key === "Escape") { setHovered(""); setActive(""); }
                  const step = { ArrowRight: 1, ArrowLeft: -1, ArrowUp: -7, ArrowDown: 7 }[e.key];
                  if (!step) return;
                  e.preventDefault();
                  const target = iso(month(delta, i + 1 + step));
                  e.currentTarget.closest(".discovery-calendar")?.querySelector<HTMLButtonElement>(`[data-date="${target}"]`)?.focus();
                }} data-date={key}>
                {i + 1}
                {(hovered || active) === key && <span role="tooltip">{label}</span>}
              </button>;
            })}
          </div>
        </div>;
      })}
    </div>
  </section>;
}
