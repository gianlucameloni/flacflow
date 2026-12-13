import { useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import type { AlbumSummary, EditionTrack, WorkspaceVersions } from "../api/types";
import { Cover } from "../components/Cover";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { useT } from "../i18n";
import { albumTitle, fmtSize, formatDuration } from "../lib";

function trackRows(tracks: EditionTrack[][]) {
  const rows = new Map<string, { disc: number; pos: number; cells: Map<number, EditionTrack> }>();
  tracks.forEach((list, i) => {
    list.forEach((track, j) => {
      const pos = track.number ?? j + 1;
      const base = `${track.disc}/${pos}`;
      let key = base;
      let occurrence = 1;
      while (rows.get(key)?.cells.has(i)) key = `${base}/${++occurrence}`;
      if (!rows.has(key)) rows.set(key, { disc: track.disc, pos, cells: new Map() });
      rows.get(key)!.cells.set(i, track);
    });
  });
  return [...rows.values()].sort((a, b) => a.disc - b.disc || a.pos - b.pos);
}

export function VersionComparison({ albums, data, initial, onClose }: {
  albums: AlbumSummary[];
  data: WorkspaceVersions;
  initial: number;
  onClose: () => void;
}) {
  const t = useT();
  const navigate = useNavigate();
  const [index, setIndex] = useState(initial);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const group = data.groups[index] ?? data.groups[0]!;
  const byId = new Map(albums.map((a) => [a.id, a]));
  const list = group.album_ids.flatMap((id) => byId.get(id) ?? []);
  const selected = albums.filter((a) => picked.has(a.id));
  const choose = (ids: number[], enabled: boolean) => setPicked((old) => {
    const next = new Set(old);
    for (const id of ids) enabled ? next.add(id) : next.delete(id);
    return next;
  });
  const preview = () => {
    const exclude = albums.filter((a) => !picked.has(a.id)).map((a) => a.id).join(",");
    void navigate({ to: "/export", search: selected.length === 1 ? { only: String(selected[0]!.id) } : { exclude } });
  };
  const cell = "border-b border-zinc-200 p-2 text-left align-top dark:border-zinc-700";
  const row = (label: string, value: (a: AlbumSummary) => ReactNode) => (
    <tr>
      <th scope="row" className={`${cell} font-medium text-zinc-500 dark:text-zinc-400`}>{label}</th>
      {list.map((a) => <td key={a.id} className={cell}>{value(a)}</td>)}
    </tr>
  );
  const [expanded, setExpanded] = useState(false);
  return (
    <Dialog open size="lg" testId="version-comparison" onClose={onClose} title={t("versions.compare")}
      subtitle={t("versions.help")}
      footer={<>
        <Button onClick={onClose}>{t("versions.later")}</Button>
        <Button variant="primary" data-testid="versions-export" disabled={!selected.length} onClick={preview}>
          {t("versions.preview", { n: selected.length })}
        </Button>
      </>}>
      {data.groups.length > 1 && (
        <select className="select w-full" aria-label={t("versions.group")} value={index} onChange={(e) => setIndex(Number(e.target.value))}>
          {data.groups.map((g, i) => {
            const a = byId.get(g.album_ids[0]!);
            return <option key={i} value={i}>{i + 1}. {a?.artist} — {a && albumTitle(a)} · {t("count.album", { n: g.album_ids.length })}</option>;
          })}
        </select>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {group.reasons.map((r) => <Badge key={r} tone="info">{t(`versions.match.${r}`)}</Badge>)}
        <Button className="ml-auto" size="sm" onClick={() => choose(group.album_ids, true)}>{t("versions.all")}</Button>
      </div>
      <div className="overflow-auto">
        <table className="w-full text-sm tabular-nums">
          <thead><tr>
            <th className={cell} scope="col">{t("versions.include")}</th>
            {list.map((a) => <th key={a.id} scope="col" className={`${cell} min-w-48 max-w-80`}>
              <label className="flex cursor-pointer items-start gap-2">
                <input type="checkbox" className="mt-1" data-testid="version-select" checked={picked.has(a.id)}
                  onChange={(e) => choose([a.id], e.target.checked)} />
                <span className="min-w-0 break-words">{albumTitle(a)}
                  <span className="block text-xs font-normal">{[a.artist, a.year, a.provider_name].filter(Boolean).join(" · ")}</span>
                  <span className="mt-1 block break-all text-xs font-normal text-zinc-500 dark:text-zinc-400">{a.folder_rel}</span>
                </span>
              </label>
            </th>)}
          </tr></thead>
          <tbody>
            {row(t("versions.source"), (a) => <>{t.msg(a.source_summary)} · {fmtSize(data.albums[a.id]!.bytes)}</>)}
            {row(t("versions.length"), (a) => <>{t("count.track", { n: a.track_count })} · {formatDuration(a.duration)}</>)}
            {row(t("common.cover"), (a) => (
              <div className="flex items-center gap-2">
                <Cover albumId={a.id} has={a.cover !== null} />
                {data.albums[a.id]!.cover?.join(" × ") ?? (a.cover ? "" : t("workspace.noCover"))}
              </div>
            ))}
            {row(t("versions.integrity"), (a) => (
              <Badge tone={a.integrity.corrupt || a.integrity.error ? "error" : a.integrity.ok === a.track_count ? "ok" : "neutral"}>
                {t("versions.verified", { n: a.integrity.ok, total: a.track_count })}
              </Badge>
            ))}
            {row(t("versions.analysis"), (a) => a.analysis.done
              ? t("versions.measured", { n: a.analysis.done, suspects: a.analysis.suspects, dr: a.analysis.levels.dr ?? "—" })
              : "—")}
            <tr><td className="py-2" colSpan={list.length + 1}>
              <Button size="sm" aria-expanded={expanded} onClick={() => setExpanded(!expanded)} data-testid="version-tracks">
                {t(expanded ? "versions.hide" : "versions.tracks")}
              </Button>
            </td></tr>
            {expanded && trackRows(list.map((a) => data.albums[a.id]!.tracks)).map(({ disc, pos, cells }, i) => {
              const first = cells.get(0)?.audio;
              const same = first && cells.size === list.length && [...cells.values()].every((c) => c.audio === first);
              return <tr key={i}>
                <th scope="row" className={cell}>{disc}.{String(pos).padStart(2, "0")}
                  {same && <div><Badge tone="ok">{t("versions.equal")}</Badge></div>}
                </th>
                {list.map((a, j) => {
                  const track = cells.get(j);
                  return <td key={a.id} className={cell}>{track ? <>{track.title} · {formatDuration(track.duration)}</> : "—"}</td>;
                })}
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("versions.selection")}</p>
    </Dialog>
  );
}
