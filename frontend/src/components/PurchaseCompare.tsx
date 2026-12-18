import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, PurchaseChoice, PurchaseComparison } from "../api/types";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function PurchaseCompare({ id, other, close }: { id: number; other: LibraryAlbum; close: () => void }) {
  const t = useT();
  const result = useQuery({ queryKey: ["albums", "compare", id, other.id], queryFn: () => api.purchaseCompare(id, other.id), retry: false });
  return <Dialog open title={t("purchase.compare")} subtitle={other.folder} size="lg" onClose={close}>
    {result.isPending && t("common.loading")}
    {result.error && <Alert tone="error">{result.error.message}</Alert>}
    {result.data && <Comparison key={result.data.token} data={result.data} close={close} />}
  </Dialog>;
}

function Comparison({ data, close }: { data: PurchaseComparison; close: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [pairs, pair] = useState<Record<number, number | null>>(() => data.choice?.pairs ?? Object.fromEntries(data.left.map(x => [x.id, x.target])));
  const [suffix, change] = useState(data.choice?.suffix ?? "");
  const save = useMutation({
    mutationFn: (action: PurchaseChoice["action"]) => api.savePurchase(data.album_id, data.library_id, { token: data.token, action, pairs, suffix }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["albums"] }); close(); },
  });
  const targets = Object.values(pairs).filter(x => x != null);
  const rest = data.right.filter(x => !targets.includes(x.id));
  const blocked = !data.available || save.isPending;
  return <div className="space-y-3 text-sm">
    <strong>{t(data.identity === "same" ? "purchase.same" : data.identity === "different" ? "purchase.different" : "purchase.unknown")}</strong>
    {!data.available ? <Alert tone="warn">{t("be.purchase.stale")}</Alert> :
      <p>{t("purchase.count", { paired: targets.length, added: data.left.length - targets.length, other: rest.length })}</p>}
    <div className="grid grid-cols-2 gap-3">
      <div><b>{t("common.workspace")}</b><p>{data.incoming.join(", ")}</p></div>
      <div><b>{t("purchase.library")}</b><p>{data.existing.join(", ")}</p></div>
    </div>
    {data.left.map(a => {
      const b = data.right.find(x => x.id === pairs[a.id]);
      const keys = b ? Object.keys(b.tags).filter(k => JSON.stringify(a.tags[k]) !== JSON.stringify(b.tags[k])) : [];
      return <div className="grid grid-cols-2 gap-3 border-t pt-2" key={a.id}>
        <div className="break-words">{a.disc}.{a.number ?? "–"} {a.title}
          <p className="text-xs">{a.format} · {formatDuration(a.duration)} {a.cover && t("purchase.cover")}</p>
        </div>
        <div>
          <select className="select w-full" aria-label={a.title} disabled={blocked} value={pairs[a.id] ?? ""}
            onChange={event => pair({ ...pairs, [a.id]: Number(event.target.value) || null })}>
            <option value="">{t("purchase.unpaired")}</option>
            {data.right.map(x => <option key={x.id} value={x.id} disabled={targets.includes(x.id) && pairs[a.id] !== x.id}>{x.disc}.{x.number ?? "–"} {x.title}</option>)}
          </select>
          {b && <p className="text-xs">{b.format} · {formatDuration(b.duration)} {b.cover && t("purchase.cover")}</p>}
          <span className="text-xs">{!data.available ? t("library.missing") : pairs[a.id] !== a.target ? t("purchase.manual") :
            t(a.reason === "audio" ? "purchase.audio" : a.reason === "metadata" ? "purchase.metadata" : a.reason === "uncertain" ? "purchase.uncertain" : "purchase.unpaired")}</span>
        </div>
        {b && keys.length > 0 && <details className="col-span-2 break-words"><summary>{t("purchase.tags")}</summary>
          {keys.map(k => <div key={k} className="grid grid-cols-2 gap-3"><span>{k} · {a.tags[k]?.join(", ") || "–"}</span><span>{b.tags[k]?.join(", ")}</span></div>)}
        </details>}
      </div>;
    })}
    {rest.length > 0 && <p>{t("purchase.library")} · {rest.map(x => x.title).join(", ")}</p>}
    {save.error && <Alert tone="error">{save.error.message}</Alert>}
    <div className="flex flex-wrap items-center gap-2 border-t pt-3">
      <label>{t("purchase.suffix")} <input className="input" value={suffix} maxLength={60} onChange={e => change(e.target.value)} /></label>
      <Button disabled={blocked || !suffix.trim()} onClick={() => save.mutate("both")}>{t("purchase.both")}</Button>
      <Button disabled={blocked} onClick={() => save.mutate("skip")}>{t("purchase.skip")}</Button>
      <Button disabled={blocked} onClick={() => save.mutate("review")}>{t("purchase.save")}</Button>
      {data.choice && <Button disabled={blocked} onClick={() => save.mutate("clear")}>{t("purchase.clear")}</Button>}
    </div>
    <p>{t("purchase.preview")}</p>
  </div>;
}
