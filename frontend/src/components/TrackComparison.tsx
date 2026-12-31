import { useState } from "react";
import { api, apiHeaders } from "../api/client";
import type { PurchaseTrack } from "../api/types";
import { MIN_PASSAGE_SECONDS } from "../audio/comparePlayback";
import { libraryAudioUrl } from "../audio/playQueue";
import { fmtNumber, useT } from "../i18n";
import { formatDuration } from "../lib";
import { AudioComparison } from "./AudioComparison";
import { alignment, type Lists, moved, musical, type Pairs, type Row, title } from "./trackAlignment";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

const filters = ["all", "different", "musical", "moved", "alternate", "extra", "unmatched", "uncertain", "pending"] as const;
const statuses = ["audio", "recording", "likely", "alternate", "manual", "uncertain", "extra"] as const;
const tones = { audio: "ok", recording: "ok", likely: "info", alternate: "accent",
  manual: "info", uncertain: "warn", extra: "neutral" } as const;
const fields = ["ISRC", "QOBUZ_TRACK_ISRC", "QOBUZ_TRACK_ID", "MUSICBRAINZ_TRACKID", "MASTERING", "REMASTERDATE",
  "ARTIST", "ARTISTS", "COMPOSER", "PRODUCER", "PERFORMER", "CONDUCTOR", "REMIXER", "FEATUREDARTIST", "GUESTARTIST", "GUESTARTISTS"];
const grid = "grid grid-cols-2 items-start gap-x-3 gap-y-1 md:grid-cols-[1fr_12rem_1fr]";

function matches(row: Row, filter: typeof filters[number]) {
  const {a, b} = row;
  switch (filter) {
    case "all": return true;
    case "different": return musical(row) || moved(row) || a?.format !== b?.format ||
      a?.duration !== b?.duration || row.status !== "audio" || fields.some(k => a?.tags[k]?.join() !== b?.tags[k]?.join());
    case "musical": return musical(row);
    case "moved": return moved(row);
    case "pending": return row.suggested;
    case "unmatched": return !a || !b;
    default: return row.status === filter;
  }
}

function highlight(text: string, other?: string) {
  if (!other || text === other) return text;
  const x = Array.from(text), y = Array.from(other);
  let start = 0, end = 0;
  while (start < x.length && x[start] === y[start]) start++;
  while (end < Math.min(x.length, y.length) - start && x.at(-1-end) === y.at(-1-end)) end++;
  if (start + end === x.length) return text;
  return <>{x.slice(0, start).join("")}<mark className="rounded-chip bg-(--surface-selected) text-inherit">
    {x.slice(start, x.length-end).join("")}</mark>{x.slice(x.length-end).join("")}</>;
}

function commonFormat(rows: PurchaseTrack[]) {
  return rows.every(row => row.format === rows[0]?.format) ? rows[0]?.format : undefined;
}

function track(row: PurchaseTrack | undefined, other: PurchaseTrack | undefined, common?: string) {
  if (!row) return <span className="record-muted">—</span>;
  return <div className="min-w-0 wrap-anywhere">
    <span className="record-muted tabular-nums">{row.disc}.{row.number ?? "–"}</span>{" "}
    <span className="font-medium">{highlight(row.title, other?.title)}</span>
    {title(row) !== row.title && <div className="record-muted">{title(row).slice(row.title.length + 3)}</div>}
    <div className="record-muted tabular-nums">{[row.duration > 0 && formatDuration(row.duration), !common && row.format].filter(Boolean).join(" · ")}</div>
  </div>;
}

type Purchase = { pairs: Pairs; edited: Set<number>; choose: (id: number, target: number | null) => void; blocked: boolean };

export function TrackComparison({ data, labels, folders, purchase }: {
  data: Lists; labels: [string, string]; folders?: (string | undefined)[]; purchase?: Purchase;
}) {
  const t = useT();
  const [filter, set] = useState<typeof filters[number]>("all");
  const [expanded, expand] = useState<string>();
  const [changes, change] = useState<Pairs>({});
  const [listen, play] = useState<[PurchaseTrack, PurchaseTrack]>();
  const pairs = purchase?.pairs ?? { ...Object.fromEntries(data.left.map(a => [a.id, a.target])), ...changes };
  const edited = purchase?.edited ?? new Set(Object.keys(changes).map(Number));
  const taken = new Set(Object.values(pairs));
  const choose = purchase?.choose ?? ((id, target) => change(prev => ({ ...prev, [id]: target })));
  const rows = alignment(data, pairs, edited);
  const visible = rows.filter(row => matches(row, filter));
  const formats = [commonFormat(data.left), commonFormat(data.right)];
  const sideLabels: [string, string] = labels[0] === labels[1]
    ? [labels[0] + " · " + (formats[0] ?? "A"), labels[1] + " · " + (formats[1] ?? "B")] : labels;
  const reasonLabel = (reason: string) => t(reason === "audio" ? "purchase.audio" : reason === "ISRC" ? "align.isrc" :
    reason === "provider" ? "align.provider" : reason === "MUSICBRAINZ_TRACKID" ? "align.mb" : reason === "metadata" ? "align.title" :
    reason === "manual" ? "purchase.manual" : reason === "unmatched" ? "purchase.unpaired" : "align.hint");
  const summary = (side: number, tracks: PurchaseTrack[]) => <div className="min-w-0 wrap-anywhere">
    <strong>{side ? "B" : "A"} · {labels[side]}</strong>
    <div className="record-muted">{[t("count.track", { n: tracks.length }),
      formatDuration(tracks.reduce((sum, track) => sum + track.duration, 0)), formats[side]].filter(Boolean).join(" · ")}</div>
  </div>;
  return <section className="text-sm" data-testid="track-comparison">
    <div className="flex flex-wrap items-center gap-2">
      {statuses.map(status => {
        const n = rows.filter(row => row.status === status).length;
        return n > 0 && <Badge key={status} tone={tones[status]}>{t(`align.${status}`)} · {n}</Badge>;
      })}
    </div>
    <div className="my-3 flex flex-wrap items-center gap-2">
      <label className="flex min-w-0 items-center gap-2"><span className="shrink-0">{t("align.filter")}</span>
        <select className="select min-w-0 w-auto" value={filter} onChange={e => set(e.target.value as typeof filter)}>
          {filters.map(f => <option key={f} value={f}>{t(`align.${f}`)} ({rows.filter(row => matches(row, f)).length})</option>)}
        </select>
      </label>
      <span className="record-muted">{t("align.summary", { paired: rows.filter(r => r.a && r.b && !r.suggested).length,
        pending: rows.filter(r => r.suggested).length })}</span>
      {!purchase && edited.size > 0 && <Button size="sm" onClick={() => change({})}>{t("common.reset")}</Button>}
    </div>
    {!purchase && <p className="record-muted mb-2">{t("align.local")}</p>}
    {folders && <details className="mb-2"><summary>{t("align.folders")}</summary>
      {folders.map((path, i) => <div key={path} className="break-all text-xs">{i ? "B" : "A"} · {path}</div>)}
    </details>}
    <div className={grid + " sticky -top-4 z-10 border-b border-zinc-200 dark:border-zinc-700 bg-(--surface-raised) p-2"}>
      {summary(0, data.left)}<div className="hidden md:block"/>{summary(1, data.right)}
    </div>
    {!visible.length && <p className="py-3">{t("align.none")}</p>}
    {visible.map(row => {
      const {a, b, status, reason, suggested} = row;
      const delta = a && b && a.duration && b.duration ? b.duration - a.duration : 0;
      const hint = a?.comparison?.id === b?.id ? a?.comparison : undefined;
      const key = a ? "a"+a.id : "b"+b?.id;
      return <div key={key} className="border-b border-zinc-200 dark:border-zinc-700 px-2 py-3">
        <div className={grid}>
          {track(a, b, formats[0])}
          <div className="col-span-2 row-start-2 flex flex-wrap items-center gap-1 text-xs md:col-span-1 md:col-start-2 md:row-start-1 md:justify-center">
            <Badge className="max-w-full whitespace-normal! wrap-anywhere" tone={tones[status]}>{t(`align.${status}`)}</Badge>
            {suggested && <span>{t("align.proposal")}</span>}
            {moved(row) && <span>{t("align.moved")}</span>}
            {Math.abs(delta) >= 0.05 && <span className="tabular-nums">{delta > 0 ? "+" : ""}{fmtNumber(delta, 1)} s</span>}
          </div>
          {track(b, a, formats[1])}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <button type="button" className="link text-xs" aria-expanded={expanded === key}
            onClick={() => expand(expanded === key ? undefined : key)}>{t("align.details")}</button>
          {a && b && Math.min(a.duration, b.duration) >= MIN_PASSAGE_SECONDS &&
            <button type="button" className="link text-xs" onClick={() => play([a, b])}>{t("align.listen")}</button>}
          {a && b && suggested && <Button size="sm" disabled={purchase?.blocked} onClick={() => choose(a.id, b.id)}>{t("align.use")}</Button>}
          {a && b && (suggested || expanded === key) && <Button size="sm" disabled={purchase?.blocked} onClick={() => choose(a.id, null)}>{t(suggested ? "align.dismiss" : "align.unpair")}</Button>}
        </div>
        {expanded === key && <div className="mt-1 text-xs wrap-anywhere">
          <p className="my-2">{[reasonLabel(reason), ...(hint?.evidence ?? []).map(key => t(`align.evidence.${key}`))].join(" · ")}</p>
          {fields.map(key => {
            const x = a?.tags[key]?.join(" · "), y = b?.tags[key]?.join(" · ");
            return (x || y) && <div key={key} className="grid grid-cols-2 gap-x-3 border-t border-zinc-200 dark:border-zinc-700 py-1 md:grid-cols-[1fr_12rem_1fr]">
              <strong className="col-span-2 md:col-span-1 md:col-start-2 md:text-center">{key}</strong>
              <span className="md:col-start-1 md:row-start-1">{highlight(x || "—", y)}</span>
              <span className="md:col-start-3 md:row-start-1">{highlight(y || "—", x)}</span>
            </div>;
          })}
          {a && <label className="mt-2 block">{t("align.pairWith")}
            <select className="select" disabled={purchase?.blocked} value={pairs[a.id] ?? ""}
              onChange={e => choose(a.id, Number(e.target.value) || null)}>
              <option value="">{t("purchase.unpaired")}</option>
              {data.right.map(r => <option key={r.id} value={r.id} disabled={taken.has(r.id) && pairs[a.id] !== r.id}>
                {r.disc}.{r.number ?? "–"} {r.title}
              </option>)}
            </select>
          </label>}
        </div>}
      </div>;
    })}
    {listen && <AudioComparison key={listen.map(r => r.id).join("-")} title={listen.map(r => r.title).join(" / ")}
      tracks={sideLabels} duration={Math.min(...listen.map(r => r.duration))} channels={Math.max(...listen.map(r => r.channels || 8))}
      url={purchase ? api.trackAudioUrl(listen[0].id) : libraryAudioUrl(listen[0].id)}
      source={{ encoded: ({start, length, rate}, signal) => {
        const url = new URL(libraryAudioUrl(listen[1].id), document.baseURI);
        url.searchParams.set("window_start", start.toFixed(6));
        url.searchParams.set("window_rate", String(rate));
        url.searchParams.set("window_length", length.toFixed(6));
        return fetch(url, { signal, headers: apiHeaders() });
      } }} onClose={() => play(undefined)} />}
  </section>;
}
