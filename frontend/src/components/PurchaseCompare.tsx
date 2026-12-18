import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, PurchaseChoice, PurchaseComparison } from "../api/types";
import { useT } from "../i18n";
import { fmtSize, formatDuration } from "../lib";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function PurchaseCompare({ id, other, close }: { id: number; other: LibraryAlbum; close: () => void }) {
  const t = useT();
  const result = useQuery({ queryKey: ["albums", "compare", id, other.id], queryFn: () => api.purchaseCompare(id, other.id), retry: false });
  return <Dialog open title={t("purchase.compare")} subtitle={other.folder} size="lg" onClose={close}>
    {result.isPending && t("common.loading")}
    {result.error && <Alert tone="error">{result.error.message}</Alert>}
    {result.data && <Comparison key={result.data.token} data={result.data} writable={other.kind === "export"} close={close} />}
  </Dialog>;
}

function Comparison({ data, writable, close }: { writable: boolean; data: PurchaseComparison; close: () => void }) {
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
    {writable && !blocked && data.identity !== "different" && targets.length > 0 &&
      <div key={JSON.stringify(pairs)} className="space-y-3">
        <CompletePurchase data={data} pairs={pairs} close={close} />
        <ReplacePurchase data={data} pairs={pairs} close={close} />
      </div>}
  </div>;
}

function CompletePurchase({ data, pairs, close }: { data: PurchaseComparison; pairs: PurchaseChoice["pairs"]; close: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [picked, setPicked] = useState<number[]>([]);
  const [same, confirm] = useState(false);
  const preview = useMutation({
    mutationFn: () => api.addPurchase(data.album_id, data.library_id, data.token, pairs),
    onSuccess: () => { setPicked([]); confirm(false); },
  });
  const apply = useMutation({
    mutationFn: () => api.addPurchase(data.album_id, data.library_id, data.token, pairs, preview.data!.token, picked, same),
    onSuccess: () => { close(); void qc.invalidateQueries(); },
  });
  return <section className="space-y-2 border-t pt-3">
    <Button disabled={preview.isPending || apply.isPending} onClick={() => preview.mutate()}>{t("complete.preview")}</Button>
    {(preview.error || apply.error) && <Alert tone="error">{(preview.error ?? apply.error)?.message}</Alert>}
    {preview.data && <fieldset className="space-y-2" disabled={apply.isPending}>
      <legend>{t("complete.title")}</legend>
      <p className="break-all font-mono">{preview.data.target}</p>
      {preview.data.files.map(f => <label className="block break-all" key={f.index}>
        <input type="checkbox" disabled={f.status !== "new"} checked={picked.includes(f.index)}
          onChange={e => setPicked(e.target.checked ? [...picked, f.index] : picked.filter(i => i !== f.index))} /> {f.name} · {fmtSize(f.size)}
        {f.status !== "new" && <span> · {t(f.status === "conflict" ? "complete.conflict" : f.status === "paired" ? "complete.paired" : "complete.unsupported")}</span>}
      </label>)}
      {!preview.data.files.some(f => f.status === "new") ? <p>{t("complete.empty")}</p> : <>
        <label className="block"><input type="checkbox" checked={same} onChange={e => confirm(e.target.checked)} /> {t("complete.confirm")}</label>
        <Button variant="primary" disabled={!same || !picked.length} onClick={() => apply.mutate()}>{t("complete.add")}</Button>
      </>}
    </fieldset>}
  </section>;
}

function ReplacePurchase({ data, pairs, close }: { data: PurchaseComparison; pairs: PurchaseChoice["pairs"]; close: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [flags, setFlags] = useState({ audio: false, tags: false, cover: false });
  const [selected, setSelected] = useState<number[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const options = { ...flags, pairs, comparison: data.token };
  const preview = useMutation({
    mutationFn: () => api.replacePurchase(data.album_id, data.library_id, options),
    onSuccess: () => { setSelected([]); setConfirmed(false); },
  });
  const apply = useMutation({
    mutationFn: () => api.replacePurchase(data.album_id, data.library_id, { ...options, token: preview.data!.token,
      selected, same_edition: confirmed, confirm_replace: confirmed }),
    onSuccess: () => { close(); void qc.invalidateQueries(); },
  });
  const bytes = preview.data?.files.filter(f => selected.includes(f.index)).reduce((n, f) => n + f.size, 0) ?? 0;
  return <details className="border-t pt-3">
    <summary className="cursor-pointer font-medium">{t("replace.title")}</summary>
    <fieldset className="space-y-3 pt-3" disabled={preview.isPending || apply.isPending}>
      <p>{t("replace.explain")}</p>
      {(["audio", "tags", "cover"] as const).map(key => <label key={key} className="block">
        <input type="checkbox" checked={flags[key]} onChange={e => {
          preview.reset(); apply.reset(); setFlags({ ...flags, [key]: e.target.checked });
        }} /> {t(`replace.${key}`)}
      </label>)}
      <Button onClick={() => preview.mutate()}>{t("replace.preview")}</Button>
      {(preview.error || apply.error) && <Alert tone="error">{(preview.error ?? apply.error)?.message}</Alert>}
      {preview.data && (!preview.data.files.length ? <p>{t("replace.empty")}</p> : <>
        {preview.data.files.map(f => <label key={f.index} className="block break-all">
          <input type="checkbox" checked={selected.includes(f.index)} onChange={e => {
            setConfirmed(false);
            setSelected(e.target.checked ? [...selected, f.index] : selected.filter(i => i !== f.index));
          }} /> {f.source} → {f.name} {f.target !== f.name && <>→ {f.target}</>} · {fmtSize(f.size)}
          {f.keys.length > 0 && <span className="block text-xs">{f.keys.join(", ")}</span>}
        </label>)}
        <p>{t("replace.space", { size: fmtSize(bytes), days: preview.data.days })}</p>
        {bytes > preview.data.free && <Alert tone="error">{t("replace.full")}</Alert>}
        <label className="block"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> {t("replace.confirm")}</label>
        <Button variant="danger" disabled={!confirmed || !selected.length || bytes > preview.data.free}
          onClick={() => apply.mutate()}>{t("replace.apply")}</Button>
      </>)}
    </fieldset>
  </details>;
}
