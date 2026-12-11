import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Send, Server, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { type Destination, type MediaServer, type MediaServerInput, type MediaServerKind, type MediaServersView, destLabel } from "../api/types";
import { useFormGuard } from "../hooks/useUnsaved";
import { fmtDateTime } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { Field } from "./ui/Field";
import { Spinner } from "./ui/Spinner";
import { labelMap, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const SECRET_LABEL = labelMap<MediaServerKind>("mediaSecret");
const URL_HINT: Record<MediaServerKind, string> = { navidrome: "http://navidrome:4533", jellyfin: "http://jellyfin:8096", plex: "http://plex:32400" };

interface Draft {
  name: string;
  kind: MediaServerKind;
  enabled: boolean;
  url: string;
  username: string;
  secret: string;
  clearSecret: boolean;
  scan: "partial" | "full";
  sections: string;
  destinations: Destination[];
  pathMap: { from: string; to: string }[];
  timeout: string;
}

function draftOf(s: MediaServer | null, view: MediaServersView): Draft {
  return {
    name: s?.name ?? "",
    kind: s?.kind ?? "navidrome",
    enabled: s?.enabled ?? true,
    url: s?.url ?? "",
    username: s?.username ?? "",
    secret: "",
    clearSecret: false,
    scan: s?.scan ?? "partial",
    sections: (s?.sections ?? []).join(", "),
    destinations: s?.destinations ?? view.destinations,
    pathMap: s?.path_map ?? [],
    timeout: String(s?.timeout ?? view.default_timeout),
  };
}

function inputOf(d: Draft, s: MediaServer | null): MediaServerInput {
  const body: MediaServerInput = {
    name: d.name.trim(),
    kind: d.kind,
    enabled: d.enabled,
    url: d.url.trim(),
    destinations: d.destinations,
    path_map: d.pathMap.filter((m) => m.from.trim() || m.to.trim()).map((m) => ({ from: m.from.trim(), to: m.to.trim() })),
    timeout: Number(d.timeout),
    secret: d.clearSecret ? "" : d.secret.trim() === "" ? (s?.kind === d.kind ? null : "") : d.secret.trim(),
  };
  if (d.kind === "navidrome") body.username = d.username.trim();
  else body.scan = d.scan;
  if (d.kind === "plex") body.sections = d.sections.split(/[,;\s]+/).filter(Boolean);
  return body;
}

function ServerCard({ server, view, onDone }: { server: MediaServer | null; view: MediaServersView; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(() => draftOf(server, view));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = (p: Partial<Draft>) => setD((x) => ({ ...x, ...p }));
  const refresh = () => void qc.invalidateQueries({ queryKey: ["media-servers"] });
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () => (server ? api.updateMediaServer(server.id, inputOf(d, server)) : api.createMediaServer(inputOf(d, null))),
    onSuccess: (s) => {
      toast(t("settings.mediaServerSaved"));
      refresh();
      if (!server) onDone();
      else setD(draftOf(s, view));
    },
  });
  const del = useMutation({
    meta: { inline: true },
    mutationFn: () => api.deleteMediaServer(server!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      refresh();
    },
  });
  const test = useMutation({
    meta: { inline: true },
    mutationFn: () => api.testMediaServer(server!.id),
    onSuccess: (r) => {
      refresh();
      toast(r.ok ? t("settings.testSucceededAddress") : t("settings.testFailedMsg", { message: t.msg(r.message) }), r.ok ? "info" : "error");
    },
  });
  const dirty = JSON.stringify(draftOf(server, view)) !== JSON.stringify(d);
  useFormGuard({
    id: `media:${server?.id ?? "new"}`,
    label: t("settings.mediaServerNamed", { name: server?.name || d.name.trim() || t("settings.newMediaServer") }),
    dirty,
    saving: save.isPending,
    valid: true,
    save: () => save.mutateAsync(),
    discard: () => (server ? setD(draftOf(server, view)) : onDone()),
  });
  const toggleDest = (x: Destination) =>
    set({ destinations: view.destinations.filter((y) => (y === x ? !d.destinations.includes(x) : d.destinations.includes(y))) });
  const setMap = (i: number, p: Partial<{ from: string; to: string }>) => set({ pathMap: d.pathMap.map((m, j) => (j === i ? { ...m, ...p } : m)) });
  const last = server?.last;
  const err = save.error ?? del.error ?? test.error;
  const tid = server ? `media-server-${server.id}` : "media-server-new";
  const kindLabel = view.kinds[d.kind];
  return (
    <div className="card space-y-3 p-4" data-testid={tid}>
      <div className="flex flex-wrap items-center gap-2">
        <Server size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
        <h3 className="text-base font-semibold">{server ? server.name : t("settings.newMediaServer")}</h3>
        <Badge tone="info">{kindLabel}</Badge>
        {server && !server.enabled && <Badge>{t("settings.off")}</Badge>}
        <label className="ml-auto flex items-center gap-2 text-sm">
          <input type="checkbox" checked={d.enabled} onChange={(e) => set({ enabled: e.target.checked })} aria-label={t("settings.mediaServerEnabled")} />
          {t("settings.enabled")}
        </label>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("common.name")}>
          <input className="input" value={d.name} onChange={(e) => set({ name: e.target.value })} aria-label={t("settings.mediaServerName")} />
        </Field>
        <Field label={t("settings.server")}>
          <select className="input" value={d.kind} disabled={!!server} onChange={(e) => set({ kind: e.target.value as MediaServerKind })} aria-label={t("settings.serverType")}>
            {(Object.keys(view.kinds) as MediaServerKind[]).map((k) => (
              <option key={k} value={k}>
                {view.kinds[k]}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("settings.serverAddress")} hint={t("settings.onlyHttpOr")} className="sm:col-span-2">
          <input className="input font-mono" spellCheck={false} value={d.url} placeholder={URL_HINT[d.kind]} onChange={(e) => set({ url: e.target.value })} aria-label={t("settings.address")} />
        </Field>
        {d.kind === "navidrome" && (
          <Field label={t("settings.username")}>
            <input className="input" autoComplete="off" value={d.username} onChange={(e) => set({ username: e.target.value })} aria-label={t("settings.username")} />
          </Field>
        )}
        <Field
          label={SECRET_LABEL[d.kind]}
          hint={server?.has_secret ? t("settings.setLeaveEmpty") : undefined}
          className={d.kind === "navidrome" ? "" : "sm:col-span-2"}
        >
          <div className="flex flex-wrap items-center gap-3">
            <input
              className="input max-w-sm flex-1 font-mono"
              type="password"
              autoComplete="off"
              value={d.secret}
              placeholder={server?.has_secret ? "••••••••" : ""}
              onChange={(e) => set({ secret: e.target.value, clearSecret: false })}
              aria-label={SECRET_LABEL[d.kind]}
            />
            {server?.has_secret && (
              <label className="flex items-center gap-1 text-xs">
                <input type="checkbox" checked={d.clearSecret} onChange={(e) => set({ clearSecret: e.target.checked, secret: "" })} />
                {t("common.remove")}
              </label>
            )}
          </div>
        </Field>
        {d.kind === "plex" && (
          <Field label={t("settings.librarySectionsIds")} hint={t("settings.shownInThe")}>
            <input className="input font-mono" value={d.sections} placeholder="1, 3" onChange={(e) => set({ sections: e.target.value })} aria-label={t("settings.plexSections")} />
          </Field>
        )}
        {d.kind !== "navidrome" && (
          <Field label={t("settings.mediaScan")}>
            <select className="input" value={d.scan} onChange={(e) => set({ scan: e.target.value as "partial" | "full" })} aria-label={t("settings.scanMode")}>
              <option value="partial">{t("settings.onlyTheExported")}</option>
              <option value="full">{t("settings.fullLibrary")}</option>
            </select>
          </Field>
        )}
        <Field label={t("settings.maximumTimePer")}>
          <input className="input w-24 tabular-nums" inputMode="numeric" value={d.timeout} onChange={(e) => set({ timeout: e.target.value })} aria-label={t("settings.maximumTime")} />
        </Field>
      </div>
      <fieldset>
        <legend className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("settings.destinationsThatTrigger")}</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {view.destinations.map((x) => (
            <label key={x} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={d.destinations.includes(x)} onChange={() => toggleDest(x)} data-testid={`media-dest-${x}`} />
              {destLabel(x)}
            </label>
          ))}
        </div>
      </fieldset>
      {d.kind !== "navidrome" && (
        <fieldset className="space-y-2">
          <legend className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("settings.pathMappingFor")}</legend>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            {t.rich("settings.pathMappingHelp", { a: <code>/export/flac</code>, b: <code>/music/flac</code> })}
          </p>
          {d.pathMap.map((m, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <input className="input min-w-40 flex-1 font-mono" spellCheck={false} placeholder="/export/flac" value={m.from} onChange={(e) => setMap(i, { from: e.target.value })} aria-label={t("settings.prefixInThe")} />
              <span aria-hidden>→</span>
              <input className="input min-w-40 flex-1 font-mono" spellCheck={false} placeholder="/music/flac" value={m.to} onChange={(e) => setMap(i, { to: e.target.value })} aria-label={t("settings.prefixOnThe")} />
              <Button variant="danger-ghost" iconOnly icon={Trash2} label={t("settings.removeMapping")} onClick={() => set({ pathMap: d.pathMap.filter((_, j) => j !== i) })} />
            </div>
          ))}
          <Button icon={Plus} onClick={() => set({ pathMap: [...d.pathMap, { from: "", to: "" }] })}>
            {t("settings.addMapping")}
          </Button>
        </fieldset>
      )}
      {err && <Alert tone="error">{errMsg(err)}</Alert>}
      <div className="flex flex-wrap items-center gap-2">
        {!server && <Button onClick={onDone}>{t("common.cancel")}</Button>}
        {server && (
          <>
            <Button icon={Send} disabled={test.isPending || dirty} title={dirty ? t("settings.saveTheChanges") : undefined} onClick={() => test.mutate()} data-testid="media-server-test">
              {test.isPending ? t("settings.testing") : t("settings.test")}
            </Button>
            <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
              {t("settings.delete")}
            </Button>
            <span className="ml-auto text-xs text-zinc-500 dark:text-zinc-400" data-testid="media-server-last">
              {last?.at ? (
                <>
                  {t.rich("settings.lastRequest", { badge: <Badge tone={last.ok ? "ok" : "error"}>{last.ok ? t("settings.succeeded") : t("settings.failed")}</Badge>, when: fmtDateTime(last.at) })}
                  {!last.ok && last.message ? ` · ${t.msg(last.message)}` : ""}
                </>
              ) : (
                t("settings.noRequestsYet")
              )}
            </span>
          </>
        )}
      </div>
      {server && (
        <ConfirmDialog
          open={confirmDelete}
          title={t("settings.deleteTheMedia")}
          message={t("settings.mediaServerDeleteMessage", { name: server.name })}
          confirmLabel={t("settings.delete")}
          danger
          busy={del.isPending}
          onConfirm={() => del.mutate()}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </div>
  );
}

export function MediaServerSettingsPanel() {
  const t = useT();
  const q = useQuery({ queryKey: ["media-servers"], queryFn: api.mediaServers });
  const [adding, setAdding] = useState(false);
  if (!q.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const view = q.data;
  return (
    <div className="space-y-4" data-testid="media-server-settings">
      {view.servers.map((s) => (
        <ServerCard key={`${s.id}:${s.last.at ?? ""}`} server={s} view={view} onDone={() => undefined} />
      ))}
      {adding ? (
        <ServerCard server={null} view={view} onDone={() => setAdding(false)} />
      ) : view.servers.length === 0 ? (
        <EmptyState
          title={t("settingsSec.mediaEmptyTitle")}
          action={
            <Button icon={Plus} onClick={() => setAdding(true)} data-testid="media-server-add">
              {t("settings.addMediaServer")}
            </Button>
          }
        >
          {t("settingsSec.mediaEmptyText")}
        </EmptyState>
      ) : (
        <Button icon={Plus} onClick={() => setAdding(true)} data-testid="media-server-add">
          {t("settings.addMediaServer")}
        </Button>
      )}
    </div>
  );
}
