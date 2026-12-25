import { useQuery } from "@tanstack/react-query";
import { ChartColumn, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { fmtNumber, fmtSize } from "../i18n/format";
import { Button } from "./ui/Button";
import { NavItem } from "./ui/NavItem";
import { Dialog } from "./ui/Dialog";
import { Alert } from "./ui/Alert";
import { errMsg } from "./SettingsShell";
import { Loading } from "./ui/QueryState";

export type Metric = { metric: string; label: string };
const headings = {
  genre: "stats.genre", decade: "stats.decade", original_decade: "stats.original",
  bitrate: "stats.bitrate", root: "stats.root", format: "stats.format", quality: "stats.quality", copies: "stats.copies",
} as const;
type Group = keyof typeof headings;
const muted = "text-sm text-zinc-500 dark:text-zinc-400";

function duration(seconds: number) {
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(n => String(n).padStart(2, "0")).join(":");
}

export function LibraryStats({ active, choose }: { active?: Metric; choose: (entry?: Metric) => void }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [original, setOriginal] = useState(false);
  const [space, setSpace] = useState(true);
  const [all, setAll] = useState(false);
  const { data, error, isPending } = useQuery({
    queryKey: ["library", "statistics"], queryFn: ({ signal }) => api.libraryStatistics(signal), enabled: open,
  });
  const title = (row: Metric) => {
    const field = row.metric.split(":")[0] as Group;
    return row.label === "?" ? t("stats.unknown") : field === "decade" || field === "original_decade"
      ? t("stats.years", { year: row.label }) : row.label;
  };
  function group(field: Group, physical = false) {
    const rows = [...(data?.groups[field] ?? [])];
    if (!rows.length) return null;
    const value = (row: typeof rows[number]) => physical && space ? row.bytes : row.count;
    if (field.endsWith("decade")) rows.sort((a, b) => Number(a.label.replace("?", "9999")) - Number(b.label.replace("?", "9999")));
    else rows.sort((a, b) => value(b) - value(a));
    const max = rows.reduce((v, row) => Math.max(v, value(row)), 1);
    return <section key={field} className="min-w-0">
      <h4 className="mb-1 font-medium">{t(headings[field])}</h4>
      {(field === "genre" && !all ? rows.slice(0, 8) : rows).map(row =>
        <button key={row.metric} type="button" className="block w-full rounded-chip px-2 py-1.5 text-left text-sm hover:bg-zinc-500/10 focus-visible:outline-indigo-500"
          onClick={() => { choose({ metric: row.metric, label: row.label }); setOpen(false); }}>
          <span className="flex items-start justify-between gap-2">
            <span className="break-all">{title(row)}</span>
            <span className="shrink-0 tabular-nums">{fmtNumber(row.count)}{physical && " · " + fmtSize(row.bytes)}</span>
          </span>
          <span aria-hidden className="mt-1 block h-1.5 rounded-chip bg-zinc-500/15">
            <span className="block h-full rounded-chip bg-indigo-500" style={{ width: (100 * value(row) / max) + "%" }} />
          </span>
        </button>)}
      {field === "genre" && rows.length > 8 && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>
        {t(all ? "stats.less" : "stats.all")}</Button>}
    </section>;
  }
  return <div className="flex flex-wrap items-center gap-2">
    <NavItem icon={ChartColumn} onClick={() => setOpen(true)}>{t("stats.open")}</NavItem>
    {active && <Button size="sm" icon={X} onClick={() => choose()}>
      {t(headings[active.metric.split(":")[0] as Group])} · {title(active)}
    </Button>}
    {open && <Dialog open size="lg" title={t("stats.open")} subtitle={t("stats.help")} onClose={() => setOpen(false)}
      footer={<Button onClick={() => setOpen(false)}>{t("common.close")}</Button>}>
      {isPending ? <Loading /> : error ? <Alert>{errMsg(error)}</Alert> : !data.files ? <p>{t("stats.empty")}</p> :
        <div className="space-y-5">
          {data.legacy > 0 && <Alert>{t("stats.refresh")}</Alert>}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(["albums", "tracks", "artists", "hours"] as const).map(key =>
              <div key={key} className="rounded-panel bg-zinc-500/10 px-3 py-2">
                <div className={muted}>{t(`stats.${key}`)}</div>
                <div className="text-xl font-semibold tabular-nums">{key === "hours" ? duration(data.seconds) : fmtNumber(data[key])}</div>
              </div>)}
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={original} onChange={e => setOriginal(e.target.checked)} />{t("stats.preferOriginal")}</label>
          <div className="grid gap-5 sm:grid-cols-2">{group(original ? "original_decade" : "decade")}{group("genre")}</div>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-500/30 pt-4">
            <h3 className="text-lg font-semibold">{t("stats.files", { n: fmtNumber(data.files) })} · {fmtSize(data.bytes)}</h3>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={space} onChange={e => setSpace(e.target.checked)} />{t("stats.bySize")}</label>
          </div>
          <p className={muted}>{t("stats.storage")}</p>
          <div className="grid gap-5 sm:grid-cols-2">{(["format", "root", "quality", "bitrate", "copies"] as const).map(key => group(key, true))}</div>
        </div>}
    </Dialog>}
  </div>;
}
