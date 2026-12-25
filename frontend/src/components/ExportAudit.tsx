import { useState } from "react";
import { useCheck } from "../api/reviews";
import type { api } from "../api/client";
import type { ExportPlan } from "../api/types";
import { useT, type MsgText } from "../i18n";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type AuditDestination = "flac" | "mp3";
type Status = "match" | "missing" | "stale" | "tags" | "artwork" | "unknown";

interface AuditRow {
  track_id: number;
  album_id: number;
  destination: AuditDestination;
  path: string;
  state: Status;
  safe_preview?: boolean;
  owned?: boolean;
  previous_path?: string;
  audio?: "match" | "different" | "unverified";
  audio_reason?: MsgText;
  artwork?: MsgText;
  reasons?: MsgText[];
  differences?: { key: string; expected: string[]; actual: string[] }[];
  gain_unverified?: boolean;
}

const statuses: Status[] = ["missing", "stale", "tags", "artwork", "unknown", "match"];
const resultTone = (state: Status) => state === "match" ? "ok" : state === "unknown" ? "neutral" : "warn";

function ResultDetail({ row }: { row: AuditRow }) {
  const t = useT();
  return <details className="border-t border-zinc-200 p-2 text-sm dark:border-zinc-700" data-testid="export-audit-row" data-state={row.state}>
    <summary className="flex cursor-pointer flex-wrap items-baseline gap-2">
      <Badge tone={resultTone(row.state)}>{t(`exportAudit.${row.state}`)}</Badge>
      <code className="break-all">{row.path || "—"}</code>
    </summary>
    <div className="space-y-2 py-2">
      {row.previous_path && <p>{t("exportAudit.previousPath", { path: row.previous_path })}</p>}
      {row.audio && <p>{row.audio_reason ? t.msg(row.audio_reason) : t(`exportAudit.audio.${row.audio}`)}</p>}
      {row.gain_unverified && <p>{t("exportAudit.gainUnverified")}</p>}
      {row.artwork && <p>{t.msg(row.artwork)}</p>}
      {row.reasons?.map((reason, i) => <p key={i}>{t.msg(reason)}</p>)}
      {!!row.differences?.length && <div className="overflow-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-zinc-200 dark:border-zinc-700">
            <th className="p-1">{t("exportAudit.field")}</th>
            <th className="p-1">{t("exportAudit.expected")}</th>
            <th className="p-1">{t("exportAudit.actual")}</th>
          </tr></thead>
          <tbody>{row.differences.map((diff) => <tr key={diff.key}>
            <th className="break-all p-1 font-normal" scope="row">{diff.key}</th>
            <td className="break-all p-1">{diff.expected.join(" · ") || "—"}</td>
            <td className="break-all p-1">{diff.actual.join(" · ") || "—"}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {row.state === "missing" && <p>{t("exportAudit.missingDetail")}</p>}
    </div>
  </details>;
}

type Summary = Pick<ExportPlan, "albums" | "profile_name">;

export function ExportAudit(props: {
  input: Parameters<typeof api.exportPlan>[0];
  plan: ExportPlan;
  onPreview: (albumId: number, destination: AuditDestination) => void;
} | { shared: string; onClose: () => void }) {
  const t = useT();
  const shared = "shared" in props ? props.shared : undefined;
  const [open, setOpen] = useState(!!shared);
  const [filter, setFilter] = useState<Status | "all" | "issues">("all");
  const { running, rows, error, start, stop, data } = useCheck<AuditRow, Summary>(
    "api/export/plan/audit?background=true",
    "input" in props ? { ...props.input, token: props.plan.token } : undefined, shared);
  function close() {
    setOpen(false);
    if ("onClose" in props) props.onClose();
  }
  const plan = "plan" in props ? props.plan : data?.context;
  const count = "plan" in props ? props.plan.items.filter(item => item.destination === "flac" || item.destination === "mp3").length : data?.total;
  if (!plan || !count) return shared ? (
    <Dialog open={open} onClose={close} title={t("exportAudit.title")}>
      <p role="status">{error || t("common.loading")}</p>
    </Dialog>
  ) : null;
  const onPreview = "onPreview" in props ? props.onPreview : undefined;
  const grouped = new Map<string, AuditRow[]>();
  const totals = new Map<Status, number>();
  for (const row of rows) {
    const key = `${row.album_id}:${row.destination}`;
    const group = grouped.get(key) ?? [];
    group.push(row);
    grouped.set(key, group);
    totals.set(row.state, (totals.get(row.state) ?? 0) + 1);
  }
  const done = !running && !error && rows.length === count;

  return <>
    {!shared && <Button size="sm" onClick={() => { setOpen(true); if (!running) start(); }}>{t("exportAudit.title")}</Button>}
    <Dialog open={open} onClose={close} title={t("exportAudit.title")} size="lg" testId="export-audit"
      subtitle={t("exportAudit.context", { name: plan.profile_name })}
      footer={<>
        {running && <Button disabled={!stop} onClick={stop}>{t("export.stopAnalysis")}</Button>}
        <Button onClick={close}>{t("common.close")}</Button>
      </>}>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("exportAudit.help")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <span role="status" className="text-sm">{t("exportAudit.progress", { n: rows.length, total: count })}</span>
        {statuses.map((status) => !!totals.get(status) && <Badge key={status} tone={resultTone(status)}>
          {t(`exportAudit.${status}`)} · {totals.get(status)}
        </Badge>)}
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {rows.length > 0 && <label className="flex flex-wrap items-center gap-2 text-sm">
        {t("exportAudit.filter")}
        <select className="select" value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
          <option value="all">{t("exportAudit.all")}</option>
          <option value="issues">{t("exportAudit.issues")}</option>
          {statuses.map((status) => <option key={status} value={status}>{t(`exportAudit.${status}`)}</option>)}
        </select>
      </label>}
      <div className="space-y-3">
        {[...grouped].map(([key, group]) => {
          const { album_id, destination } = group[0]!;
          const selected = group.filter((row) => filter === "all" || row.state === filter || (filter === "issues" && row.state !== "match"));
          if (!selected.length) return null;
          const safeMissing = group.some((row) => row.state === "missing" && row.safe_preview)
            && !group.some((row) => row.previous_path || (row.state === "unknown" && !row.audio));
          const safeOverwrite = group.some((row) => row.state !== "missing" && row.safe_preview)
            && group.every((row) => row.owned || (row.state === "missing" && row.safe_preview));
          return <section key={key} className="card overflow-hidden" data-testid="export-audit-album">
            <div className="flex flex-wrap items-center justify-between gap-2 p-2">
              <h3 className="text-sm font-semibold">{plan.albums[album_id]} · {destination.toUpperCase()}</h3>
              {onPreview && done && (safeMissing || safeOverwrite) && <Button size="sm" onClick={() => {
                close();
                onPreview(album_id, destination);
              }}>{t(safeOverwrite ? "exportAudit.preview" : "exportAudit.previewMissing")}</Button>}
            </div>
            {selected.map((row) => <ResultDetail key={row.track_id} row={row} />)}
          </section>;
        })}
      </div>
    </Dialog>
  </>;
}
