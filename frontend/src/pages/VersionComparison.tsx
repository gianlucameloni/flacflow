import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { AlbumSummary, EditionTrack, WorkspaceVersions } from "../api/types";
import { Cover } from "../components/Cover";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { useT } from "../i18n";
import { albumTitle, fmtSize, formatDuration } from "../lib";
import { VersionIntegration } from "./VersionIntegration";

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

function useVersionDecision(onSuccess?: (remaining: WorkspaceVersions["groups"]) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.resolveVersions,
    onSuccess: async (_, decision) => {
      await qc.invalidateQueries({ queryKey: ["albums"] });
      const review = qc.getQueryData<WorkspaceVersions>(["albums", "versions", decision.workspace_id]);
      onSuccess?.(review?.groups ?? []);
    },
  });
}

export function RestoreVersion({ workspaceId, albumId }: { workspaceId: number; albumId: number }) {
  const t = useT();
  const restore = useVersionDecision();
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button size="sm" disabled={restore.isPending} onClick={() => restore.mutate({ workspace_id: workspaceId, action: "restore", album_id: albumId })}>
        {t("versions.restore")}
      </Button>
      {restore.error && <span role="alert" className="text-sm text-red-700 dark:text-red-400">{restore.error.message}</span>}
    </span>
  );
}

export function VersionComparison({ albums, data, initial, continueReview = false, onApplied, onClose }: {
  albums: AlbumSummary[];
  data: WorkspaceVersions;
  initial: number;
  continueReview?: boolean;
  onApplied?: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const [cursor, setCursor] = useState({ token: data.groups[initial]?.token, index: initial });
  const [picked, setPicked] = useState<{ token: string; id: number } | null>(null);
  const [integration, setIntegration] = useState(false);
  // The refreshed groups can render before the mutation finishes. The next group
  // takes the resolved group's slot, wrapping to the first after the last.
  const group = data.groups.find((item) => item.token === cursor.token) ?? data.groups[cursor.index] ?? data.groups[0]!;
  const finish = () => {
    onApplied?.();
    onClose();
  };
  const resolution = useVersionDecision((remaining) => {
    const next = remaining[cursor.index] ?? remaining[0];
    if (!continueReview || !next) {
      finish();
      return;
    }
    setPicked(null);
    setCursor({ token: next.token, index: remaining.indexOf(next) });
  });
  const byId = new Map(albums.map((a) => [a.id, a]));
  const list = group.album_ids.flatMap((id) => byId.get(id) ?? []);
  const valid = list.length === group.album_ids.length;
  // Compare exact audio file totals in display order. A tie keeps the leftmost copy.
  const selected = picked?.token === group.token
    ? list.find((a) => a.id === picked.id)
    : valid && list.length ? list.reduce((best, album) =>
      data.albums[album.id]!.bytes > data.albums[best.id]!.bytes ? album : best) : undefined;
  const manualIds = group.manual ? group.album_ids : undefined;
  const context = { workspace_id: data.workspace_id, token: group.token };
  const cell = "border-b border-zinc-200 p-2 text-left align-top dark:border-zinc-700";
  const row = (label: string, value: (a: AlbumSummary) => ReactNode, highlight = false) => (
    <tr key={label} className={highlight ? "bg-amber-50/60 dark:bg-amber-400/10" : ""}>
      <th scope="row" className={`${cell} font-medium text-zinc-500 dark:text-zinc-400`}>{label}</th>
      {list.map((a) => <td key={a.id} className={cell}>{value(a)}</td>)}
    </tr>
  );
  const tags = Object.keys(data.albums[group.album_ids[0]!]!.tags);
  if (integration && selected && valid) {
    return <VersionIntegration workspaceId={data.workspace_id} group={group.token} manualIds={manualIds} audio={selected}
      alternatives={list.filter((album) => album.id !== selected.id)}
      onBack={() => setIntegration(false)} onApply={finish} />;
  }
  return (
    <Dialog enterPrimary open size="full" busy={resolution.isPending} testId="version-comparison" onClose={onClose} title={t("versions.compare")}
      subtitle={t(group.manual ? "versions.manualHelp" : "versions.help")}
      footer={<>
        <Button disabled={resolution.isPending} onClick={onClose}>{t(group.manual ? "common.cancel" : "versions.later")}</Button>
        {!group.manual && <Button disabled={!valid || resolution.isPending} onClick={() => resolution.mutate({ ...context, action: "distinct" })}>
          {t("versions.distinct")}
        </Button>}
        <Button disabled={!selected || !valid || resolution.isPending} onClick={() => setIntegration(true)}>
          {t("versionIntegration.open")}
        </Button>
        <Button variant="primary" data-testid="versions-choose" disabled={!selected || !valid || resolution.isPending}
          onClick={() => selected && resolution.mutate({ ...context, action: "choose", manual_ids: manualIds, album_id: selected.id })}>
          {t("versions.choose")}
        </Button>
      </>}>
      {data.groups.length > 1 && (
        <select className="select w-full" aria-label={t("versions.group")} value={group.token} disabled={resolution.isPending} onChange={(e) => {
          setCursor({ token: e.target.value, index: e.target.selectedIndex });
          setPicked(null);
          resolution.reset();
        }}>
          {data.groups.map((g) => {
            const a = byId.get(g.album_ids[0]!);
            return <option key={g.token} value={g.token}>{a?.artist} — {a && albumTitle(a)} · {t("count.album", { n: g.album_ids.length })}</option>;
          })}
        </select>
      )}
      {resolution.error && <Alert tone="error">{resolution.error.message}</Alert>}
      <div className="flex flex-wrap items-center gap-2">
        {group.titles_now_match && <Badge tone="info">{t("versions.titlesNowMatch")}</Badge>}
        {group.reasons.map((r) => <Badge key={r} tone="info">{t(`versions.match.${r}`)}</Badge>)}
      </div>
      <div className="overflow-auto">
        <table className="w-full table-fixed wrap-anywhere text-sm tabular-nums" style={{ minWidth: `${12 + 16 * list.length}rem` }}>
          <colgroup>
            <col className="w-48" />
            <col span={list.length} />
          </colgroup>
          <thead><tr>
            <th className={cell} scope="col">{t("versions.include")}</th>
            {list.map((a) => <th key={a.id} scope="col" className={cell}>
              <label className="flex cursor-pointer items-start gap-2">
                <input type="radio" name="workspace-version" className="mt-1" data-testid="version-select" checked={selected?.id === a.id}
                  disabled={resolution.isPending} onChange={() => setPicked({ token: group.token, id: a.id })} />
                <span className="min-w-0">{albumTitle(a)}
                  <span className="block text-xs font-normal">{[a.artist, a.year, a.provider_name].filter(Boolean).join(" · ")}</span>
                  <span className="mt-1 block text-xs font-normal text-zinc-500 dark:text-zinc-400">{a.folder_rel}</span>
                </span>
              </label>
            </th>)}
          </tr></thead>
          <tbody>
            {row(t("versions.source"), (a) => <>{t.msg(a.source_summary)} · {fmtSize(data.albums[a.id]!.bytes)}</>)}
            {row(t("versions.length"), (a) => <>{t("count.track", { n: a.track_count })} · {formatDuration(a.duration)}</>)}
            {row(t("common.cover"), (a) => (
              <div className="flex items-center gap-2">
                <Cover albumId={a.id} has={a.cover !== null} size={128} px={88} />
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
            {tags.map((tag) => {
              const values = list.map((a) => data.albums[a.id]!.tags[tag]!.join(" · "));
              return values.some(Boolean) && row(tag, (a) => (
                data.albums[a.id]!.tags[tag]!.join(" · ") || "—"
              ), new Set(values).size > 1);
            })}
          </tbody>
          <tbody>
            <tr>
              <th scope="rowgroup" colSpan={list.length + 1} className="px-2 pt-4 pb-2 text-left">
                <h3 className="font-semibold">{t("versions.tracks")}</h3>
              </th>
            </tr>
            {trackRows(list.map((a) => data.albums[a.id]!.tracks)).map(({ disc, pos, cells }, i) => {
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
    </Dialog>
  );
}
