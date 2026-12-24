import { setPrivateListening, usePrivateListening } from "../audio/sharedListening";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Listener } from "../api/client";
import { listenersKey, selectListener, useListeners } from "../audio/listeners";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

export function ListenerSelect({ player = false, trackListener }: { player?: boolean; trackListener?: number }) {
  const { profiles, id } = useListeners();
  const t = useT();
  const hidden = usePrivateListening();
  const owner = profiles.find(row => row.id === trackListener);
  if (!player && profiles.length < 2) return null;
  return <div className="flex min-w-0 flex-wrap items-center gap-2">
    {player && owner && owner.id !== id && <span className="break-words text-sm" role="status">{t("listeners.current", { name: owner.name })}</span>}
    {player && <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={hidden} onChange={event => setPrivateListening(event.target.checked)} />
      {t("listeners.private")}
    </label>}
    {profiles.length > 1 && <label className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
    {t(player ? "listeners.next" : "listeners.select")}
    <select style={{ maxWidth: "min(100%, 16rem)" }} className="select min-w-0" value={id} onChange={event => selectListener(Number(event.target.value))}>
      {profiles.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
    </select>
  </label>}
  </div>;
}

export function ListenerSettings() {
  const t = useT();
  const qc = useQueryClient();
  const { profiles, error } = useListeners();
  const [edit, setEdit] = useState<Listener | "new">();
  const [name, setName] = useState("");
  const [inspect, setInspect] = useState<Listener>();
  const preview = useQuery({
    queryKey: [...listenersKey, inspect?.id], queryFn: () => api.listenerContents(inspect!.id),
    enabled: !!inspect, refetchOnWindowFocus: false, gcTime: 0,
  });
  const action = useMutation({
    meta: { inline: true },
    mutationFn: (save: () => Promise<unknown>) => save(),
    onSuccess: async () => {
      setEdit(undefined);
      setInspect(undefined);
      await qc.invalidateQueries({ queryKey: listenersKey });
    },
  });
  const busy = action.isPending;
  const message = action.error && <Alert tone="error">{action.error.message}</Alert>;
  const info = preview.data;
  return <div className="grid gap-3">
    {error && <Alert tone="error">{error.message}</Alert>}
    <ListenerSelect />
    {profiles.map(row => <section key={row.id} className="card flex flex-wrap items-center gap-2 p-4">
      <h3 className="min-w-0 flex-1 break-words font-semibold">{row.name}</h3>
      {row.is_default ? <span className="text-sm">{t("listeners.default")}</span> :
        <Button size="sm" disabled={busy} onClick={() => action.mutate(() => api.defaultListener(row.id))}>{t("listeners.makeDefault")}</Button>}
      <Button size="sm" disabled={busy} onClick={() => { action.reset(); setName(row.name); setEdit(row); }}>{t("listeners.rename")}</Button>
      <Button size="sm" disabled={busy} onClick={() => { action.reset(); setInspect(row); }}>{t("listeners.details")}</Button>
    </section>)}
    {!edit && !inspect && message}
    <div><Button disabled={busy} onClick={() => { action.reset(); setName(""); setEdit("new"); }}>{t("listeners.add")}</Button></div>
    {edit && <Dialog open enterPrimary size="sm" title={t(edit === "new" ? "listeners.add" : "listeners.rename")}
      busy={busy} onClose={() => setEdit(undefined)} footer={<>
        <Button disabled={busy} onClick={() => setEdit(undefined)}>{t("common.cancel")}</Button>
        <Button type="submit" form="listener-name" disabled={busy || !name.trim()} variant="primary">{t("common.save")}</Button>
      </>}>
      <form id="listener-name" onSubmit={event => {
        event.preventDefault();
        if (name.trim() && !busy) action.mutate(() => api.saveListener(name.trim(), edit === "new" ? undefined : edit.id));
      }}>
        <Field label={t("listeners.name")}><input className="input w-full" value={name} onChange={e => setName(e.target.value)} maxLength={80} required /></Field>
      </form>
      {message}
    </Dialog>}
    {inspect && <Dialog open destructive busy={busy} title={inspect.name} onClose={() => setInspect(undefined)}
      footer={<><Button disabled={busy} onClick={() => setInspect(undefined)}>{t("common.cancel")}</Button>
        {info && inspect.id !== 1 && !inspect.is_default && !info.devices.length &&
          <Button variant="danger" disabled={busy} onClick={() => action.mutate(() => api.removeListener(inspect.id, info))}>{t("listeners.delete")}</Button>}
      </>}>
      {preview.error && <Alert tone="error">{preview.error.message}</Alert>}
      {info && <div className="grid gap-2 text-sm">
        <p>{t("listeners.counts", { plays: info.plays, favorites: info.favorites, playlists: info.playlists })}</p>
        {!!info.devices.length && <p className="break-words">{t("listeners.devices", { names: info.devices.join(", ") })}</p>}
        <p>{t(inspect.id === 1 ? "listeners.original" : inspect.is_default ? "listeners.changeDefault" :
          info.devices.length ? "listeners.reassign" : "listeners.warning")}</p>
      </div>}
      {message}
    </Dialog>}
  </div>;
}
