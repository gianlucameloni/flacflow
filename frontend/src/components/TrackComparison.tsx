import { useState } from "react";
import type { PurchaseComparison, PurchaseTrack } from "../api/types";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

type Lists = Pick<PurchaseComparison, "left" | "right">;
const filters = ["all", "different", "extra", "unmatched", "uncertain"] as const;

function title(track: PurchaseTrack) {
  return [track.title, ...["TITLE_ORIGINAL", "TITLE_INTL"].flatMap(key => track.tags[key] ?? [])]
    .filter((name, i, names) => name && names.indexOf(name) === i).join(" · ");
}

export function TrackComparison({ data, choose, taken = [] }: {
  data: Lists; choose?: (left: number, right: number) => void; taken?: number[];
}) {
  const t = useT();
  const [filter, set] = useState<typeof filters[number]>("all");
  const byId = new Map(data.right.map(row => [row.id, row]));
  const rows: { a?: PurchaseTrack; b?: PurchaseTrack; reason: string; suggested?: boolean }[] =
    data.left.map(a => ({ a, b: byId.get(a.target ?? a.suggestion ?? -1), reason: a.reason, suggested: !!a.suggestion }));
  const used = new Set(rows.map(r => r.b?.id));
  for (const b of data.right) if (!used.has(b.id)) rows.push({ b, reason: "unmatched" });
  const visible = rows.filter(({ a, b, reason }) => {
    if (filter === "uncertain") return reason === "uncertain";
    if (filter === "extra") return !a || (!b && reason === "unmatched");
    if (filter === "unmatched") return !a || !b;
    return filter === "all" || !a || !b || title(a) !== title(b) || a.number !== b.number ||
      a.disc !== b.disc || a.format !== b.format || a.duration !== b.duration || reason !== "audio";
  });
  const track = (row?: PurchaseTrack) => row ? <div className="min-w-0 wrap-anywhere">
    {row.disc}.{row.number ?? "–"} {title(row)}
    <div className="text-xs">{row.format}</div>
  </div> : <span>—</span>;
  return <section className="space-y-2 text-sm" data-testid="track-comparison">
    <label>{t("align.filter")} <select className="select max-w-full" value={filter}
      onChange={e => set(e.target.value as typeof filter)}>
      {filters.map(f => <option key={f} value={f}>{t(`align.${f}` as const)}</option>)}
    </select></label>
    <p>{t("align.summary", { paired: rows.filter(r => r.a && r.b).length, a: data.left.length, b: data.right.length })}</p>
    {!visible.length && <p>{t("align.none")}</p>}
    {visible.map(({ a, b, reason, suggested }) => <div key={a ? "a"+a.id : "b"+b?.id} className="grid grid-cols-2 gap-2 border-t pt-2">
      {track(a)}{track(b)}
      <div className="col-span-2 flex flex-wrap items-center gap-2 text-xs">
        {t(reason === "audio" ? "purchase.audio" : reason === "ISRC" ? "align.isrc" :
          reason === "provider" ? "align.provider" : reason === "MUSICBRAINZ_TRACKID" ? "align.mb" : reason === "metadata" ? "align.title" :
          reason === "uncertain" ? "purchase.uncertain" : "purchase.unpaired")}
        {suggested && a && b && choose && <Button size="sm" disabled={taken.includes(b.id)}
          onClick={() => choose(a.id, b.id)}>{t("align.use")}</Button>}
      </div>
    </div>)}
  </section>;
}
