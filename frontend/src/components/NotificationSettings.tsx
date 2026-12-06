import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Plus, Send, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { NotificationInput, NotificationKind, NotificationTarget, NotificationsView } from "../api/types";
import { fmtDateTime } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Spinner } from "./ui/Spinner";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const KIND_LABEL: Record<NotificationKind, string> = { ntfy: "ntfy", gotify: "Gotify", webhook: "Webhook generico" };

interface Draft {
  name: string;
  kind: NotificationKind;
  enabled: boolean;
  events: string[];
  url: string;
  topic: string;
  priority: string;
  token: string;
  clearToken: boolean;
  template: string;
  headersText: string;
  headersTouched: boolean;
}

function draftOf(t: NotificationTarget | null, view: NotificationsView): Draft {
  return {
    name: t?.name ?? "",
    kind: t?.kind ?? "ntfy",
    enabled: t?.enabled ?? true,
    events: t?.events ?? ["export_finished", "export_failed", "purchases_new"],
    url: t?.url ?? "",
    topic: t?.topic ?? "",
    priority: String(t?.priority ?? (t?.kind === "gotify" ? 5 : 3)),
    token: "",
    clearToken: false,
    template: t?.template ?? view.default_template,
    headersText: "",
    headersTouched: false,
  };
}

function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const i = line.indexOf(":");
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

function inputOf(d: Draft, t: NotificationTarget | null): NotificationInput {
  const body: NotificationInput = { name: d.name.trim(), kind: d.kind, enabled: d.enabled, events: d.events, url: d.url.trim() };
  if (d.kind === "ntfy") {
    body.topic = d.topic.trim();
    body.priority = Number(d.priority);
  }
  if (d.kind === "gotify") body.priority = Number(d.priority);
  if (d.kind !== "webhook") body.token = d.clearToken ? "" : d.token.trim() === "" ? (t?.kind === d.kind ? null : "") : d.token.trim();
  else {
    body.template = d.template;
    body.headers = d.headersTouched ? parseHeaders(d.headersText) : t?.kind === "webhook" ? null : {};
  }
  return body;
}

function TargetCard({ target, view, onDone }: { target: NotificationTarget | null; view: NotificationsView; onDone: () => void }) {
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(() => draftOf(target, view));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = (p: Partial<Draft>) => setD((x) => ({ ...x, ...p }));
  const refresh = () => void qc.invalidateQueries({ queryKey: ["notifications"] });
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => (target ? api.updateNotification(target.id, inputOf(d, target)) : api.createNotification(inputOf(d, null))),
    onSuccess: (t) => {
      toast("Notifica salvata");
      refresh();
      if (!target) onDone();
      else setD(draftOf(t, view));
    },
  });
  const del = useMutation({
    meta: { inline: true },
    mutationFn: () => api.deleteNotification(target!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      refresh();
    },
  });
  const test = useMutation({
    meta: { inline: true },
    mutationFn: () => api.testNotification(target!.id),
    onSuccess: (r) => {
      refresh();
      toast(r.ok ? "Notifica di prova inviata" : `Invio non riuscito: ${r.message}`, r.ok ? "info" : "error");
    },
  });
  const dirty = !target || JSON.stringify(draftOf(target, view)) !== JSON.stringify(d);
  const toggleEvent = (ev: string) => set({ events: d.events.includes(ev) ? d.events.filter((e) => e !== ev) : [...d.events, ev] });
  const last = target?.last;
  const err = save.error ?? del.error ?? test.error;
  const tid = target ? `notification-${target.id}` : "notification-new";
  return (
    <div className="card space-y-3 p-4" data-testid={tid}>
      <div className="flex flex-wrap items-center gap-2">
        <Bell size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
        <h3 className="text-base font-semibold">{target ? target.name : "Nuova notifica"}</h3>
        <Badge tone="info">{KIND_LABEL[d.kind]}</Badge>
        {target && !target.enabled && <Badge>spenta</Badge>}
        <label className="ml-auto flex items-center gap-2 text-sm">
          <input type="checkbox" checked={d.enabled} onChange={(e) => set({ enabled: e.target.checked })} aria-label="Notifica attiva" />
          Attiva
        </label>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Nome">
          <input className="input" value={d.name} onChange={(e) => set({ name: e.target.value })} aria-label="Nome della notifica" />
        </Field>
        <Field label="Servizio">
          <select
            className="input"
            value={d.kind}
            disabled={!!target}
            onChange={(e) => set({ kind: e.target.value as NotificationKind, priority: e.target.value === "gotify" ? "5" : "3" })}
            aria-label="Servizio"
          >
            {(Object.keys(KIND_LABEL) as NotificationKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </select>
        </Field>
        <Field
          label={d.kind === "webhook" ? "URL del webhook" : "URL del server"}
          hint="Solo indirizzi http:// o https://"
          className="sm:col-span-2"
        >
          <input className="input font-mono" spellCheck={false} value={d.url} placeholder={d.kind === "gotify" ? "http://gotify.local" : "https://ntfy.sh"} onChange={(e) => set({ url: e.target.value })} aria-label="URL" />
        </Field>
        {d.kind === "ntfy" && (
          <Field label="Argomento (topic)">
            <input className="input font-mono" value={d.topic} onChange={(e) => set({ topic: e.target.value })} aria-label="Argomento" />
          </Field>
        )}
        {d.kind !== "webhook" && (
          <Field label={d.kind === "ntfy" ? "Priorità (1-5)" : "Priorità (0-10)"}>
            <input className="input w-24 tabular-nums" inputMode="numeric" value={d.priority} onChange={(e) => set({ priority: e.target.value })} aria-label="Priorità" />
          </Field>
        )}
        {d.kind !== "webhook" && (
          <Field
            label={d.kind === "ntfy" ? "Token di accesso (facoltativo)" : "Token dell'applicazione"}
            hint={target?.has_token ? "Impostato: lascia vuoto per non modificarlo. Il valore non viene mai mostrato." : undefined}
            className="sm:col-span-2"
          >
            <div className="flex flex-wrap items-center gap-3">
              <input
                className="input max-w-sm flex-1 font-mono"
                type="password"
                autoComplete="off"
                value={d.token}
                placeholder={target?.has_token ? "••••••••" : ""}
                onChange={(e) => set({ token: e.target.value, clearToken: false })}
                aria-label="Token"
              />
              {target?.has_token && (
                <label className="flex items-center gap-1 text-xs">
                  <input type="checkbox" checked={d.clearToken} onChange={(e) => set({ clearToken: e.target.checked, token: "" })} />
                  Rimuovi il token
                </label>
              )}
            </div>
          </Field>
        )}
        {d.kind === "webhook" && (
          <>
            <Field
              label="Corpo della richiesta (JSON, metodo POST)"
              hint={
                <>
                  Segnaposto: {view.placeholders.map((p) => `{${p}}`).join(" ")}. Vanno dentro le virgolette dei testi.
                </>
              }
              className="sm:col-span-2"
            >
              <textarea className="input h-24 font-mono text-xs" spellCheck={false} value={d.template} onChange={(e) => set({ template: e.target.value })} aria-label="Modello del corpo" />
            </Field>
            <Field
              label="Intestazioni (una per riga, «Nome: valore»)"
              hint={
                target?.header_names?.length
                  ? `Impostate: ${target.header_names.join(", ")} (i valori non vengono mostrati). Scrivi qui per sostituirle tutte.`
                  : "Facoltative, ad esempio Authorization."
              }
              className="sm:col-span-2"
            >
              <textarea className="input h-16 font-mono text-xs" spellCheck={false} value={d.headersText} onChange={(e) => set({ headersText: e.target.value, headersTouched: true })} aria-label="Intestazioni" />
            </Field>
          </>
        )}
      </div>
      <fieldset>
        <legend className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">Eventi</legend>
        <div className="grid gap-1 sm:grid-cols-2">
          {Object.entries(view.events).map(([ev, label]) => (
            <label key={ev} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={d.events.includes(ev)} onChange={() => toggleEvent(ev)} data-testid={`event-${ev}`} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      {err && <Alert tone="error">{errMsg(err)}</Alert>}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()} data-testid="notification-save">
          {save.isPending ? "Salvataggio…" : "Salva"}
        </Button>
        {!target && <Button onClick={onDone}>Annulla</Button>}
        {target && (
          <>
            <Button icon={Send} disabled={test.isPending || dirty} title={dirty ? "Salva prima le modifiche" : undefined} onClick={() => test.mutate()} data-testid="notification-test">
              {test.isPending ? "Invio…" : "Invia notifica di prova"}
            </Button>
            <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
              Elimina
            </Button>
            <span className="ml-auto text-xs text-zinc-500 dark:text-zinc-400" data-testid="notification-last">
              {last?.at ? (
                <>
                  Ultimo invio: <Badge tone={last.ok ? "ok" : "error"}>{last.ok ? "riuscito" : "non riuscito"}</Badge> {fmtDateTime(last.at)}
                  {!last.ok && last.message ? ` · ${last.message}` : ""}
                </>
              ) : (
                "Nessun invio finora"
              )}
            </span>
          </>
        )}
      </div>
      {target && (
        <ConfirmDialog
          open={confirmDelete}
          title="Eliminare la notifica?"
          message={`«${target.name}» non riceverà più messaggi.`}
          confirmLabel="Elimina"
          danger
          busy={del.isPending}
          onConfirm={() => del.mutate()}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </div>
  );
}

export function NotificationSettingsPanel() {
  const q = useQuery({ queryKey: ["notifications"], queryFn: api.notifications });
  const [adding, setAdding] = useState(false);
  if (!q.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  const view = q.data;
  return (
    <div className="space-y-4" data-testid="notification-settings">
      <Alert tone="info">
        FlacFlow può avvisarti con ntfy, Gotify o un webhook generico. L&apos;invio avviene in secondo plano (5 secondi di attesa, un solo
        nuovo tentativo) e non rallenta né blocca mai un export. I token restano nel database di FlacFlow e non vengono mai mostrati né
        esportati con le impostazioni, salvo richiesta esplicita.
      </Alert>
      {view.targets.map((t) => (
        <TargetCard key={`${t.id}:${t.last.at ?? ""}`} target={t} view={view} onDone={() => undefined} />
      ))}
      {adding ? (
        <TargetCard target={null} view={view} onDone={() => setAdding(false)} />
      ) : (
        <Button icon={Plus} onClick={() => setAdding(true)} data-testid="notification-add">
          Aggiungi notifica
        </Button>
      )}
    </div>
  );
}
