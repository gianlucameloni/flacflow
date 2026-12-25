import { useListeners } from "../audio/listeners";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api } from "../api/client";
import type { SubsonicCredentials, SubsonicDevice, SubsonicFormat } from "../api/types";
import { useT } from "../i18n";
import { ConfirmDialog } from "./ConfirmDialog";
import { errMsg, SectionShell } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";
import { Loading } from "./ui/QueryState";

const queryKey = ["subsonic-settings"];
const muted = "text-sm text-zinc-500 dark:text-zinc-400";
const restPath = "/rest";
const rawFormat = "raw";

function DeviceEditor({ device, onClose, onSaved }: {
  device: SubsonicDevice | null;
  onClose: () => void;
  onSaved: (credentials?: SubsonicCredentials) => void;
}) {
  const t = useT();
  const formId = useId();
  const { profiles, id } = useListeners();
  const [listener, setListener] = useState<number | undefined>(device ? device.profile_id ?? 0 : undefined);
  const scope = listener ?? id;
  const [name, setName] = useState(device?.name ?? "");
  const [format, setFormat] = useState<SubsonicFormat>(device?.format ?? "");
  const folders = useQuery({ queryKey: ["library", "folders"], queryFn: api.libraryFolders });
  const exports = folders.data?.filter(folder => folder.kind === "export") ?? [];
  const [limited, setLimited] = useState(device?.folder_ids != null);
  const [selected, setSelected] = useState(device?.folder_ids ?? []);
  const folderIds = exports.filter(folder => selected.includes(folder.id)).map(folder => folder.id);
  const invalidFolders = limited && (!folderIds.length || folders.isError || folders.isPending);
  const save = useMutation({
    meta: { inline: true },
    mutationFn: async () => {
      if (scope === undefined) return;
      const input = { name: name.trim(), format, profile_id: scope || null, folder_ids: limited ? folderIds : null };
      if (device) {
        await api.updateSubsonicDevice(device.username, input);
        onSaved();
      } else {
        // Keep the new password in the credentials dialog state only.
        onSaved(await api.createSubsonicDevice(input));
      }
    },
  });
  return (
    <Dialog
      enterPrimary
      open
      onClose={onClose}
      title={t(device ? "subsonic.editDevice" : "subsonic.addDevice")}
      size="sm"
      busy={save.isPending}
      footer={
        <>
          <Button onClick={onClose} disabled={save.isPending}>{t("common.cancel")}</Button>
          <Button type="submit" form={formId} variant="primary" disabled={!name.trim() || invalidFolders || save.isPending || scope === undefined}>
            {t(device ? "common.save" : "subsonic.createDevice")}
          </Button>
        </>
      }
    >
      <form id={formId} className="space-y-3" onSubmit={(event) => {
        event.preventDefault();
        if (name.trim() && !invalidFolders && !save.isPending) save.mutate();
      }}>
        <Field label={t("subsonic.deviceName")}>
          <input className="input w-full" value={name} onChange={(event) => setName(event.target.value)} maxLength={80} disabled={save.isPending} required />
        </Field>
        <Field label={t("listeners.select")}>
          <select className="select w-full" value={scope ?? ""} onChange={(e) => setListener(Number(e.target.value))} disabled={save.isPending}>
            {profiles.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
            <option value={0}>{t("listeners.legacy")}</option>
          </select>
        </Field>
        <fieldset className="min-w-0 space-y-1 text-sm" disabled={save.isPending}>
          <legend className="font-medium">{t("subsonic.folders")}</legend>
          <label className="flex min-h-9 items-center gap-2">
            <input type="radio" name="folders" checked={!limited} onChange={() => setLimited(false)} />
            {t("subsonic.allFolders")}
          </label>
          <label className="flex min-h-9 items-center gap-2">
            <input type="radio" name="folders" checked={limited} onChange={() => setLimited(true)} />
            {t("subsonic.selectedFolders")}
          </label>
          {limited && <div className="space-y-1 pl-5">
            {folders.isPending ? <Loading /> : folders.error ? <Alert tone="error">{errMsg(folders.error)}</Alert> :
              !exports.length ? <p className={muted}>{t("subsonic.noFolders")}</p> : <>
                {exports.map(folder => (
                  <label key={folder.id} className="flex min-h-10 items-center gap-2">
                    <input type="checkbox" checked={selected.includes(folder.id)}
                      onChange={event => setSelected(event.target.checked ? [...selected, folder.id] : selected.filter(fid => fid !== folder.id))} />
                    <span className="font-mono text-xs [overflow-wrap:anywhere]">{folder.path}</span>
                  </label>
                ))}
                {selected.length > folderIds.length && <Alert tone="warn">{t("subsonic.removedFolder")}</Alert>}
                <p className={muted}>{t("subsonic.folderHelp")}</p>
              </>}
          </div>}
        </fieldset>
        <Field label={t("subsonic.format")}>
          <select className="select w-full" value={format} onChange={(event) => setFormat(event.target.value as SubsonicFormat)} disabled={save.isPending}>
            <option value="">{t("subsonic.automatic")}</option>
            <option value="FLAC">FLAC</option>
            <option value="MP3">MP3</option>
          </select>
        </Field>
        {save.error && <Alert tone="error">{errMsg(save.error)}</Alert>}
      </form>
    </Dialog>
  );
}

function CredentialsDialog({ credentials, onClose }: { credentials: SubsonicCredentials; onClose: () => void }) {
  const t = useT();
  return (
    <Dialog open onClose={onClose} title={t("subsonic.credentials")} size="sm" footer={<Button onClick={onClose}>{t("common.close")}</Button>}>
      <Alert tone="warn">{t("subsonic.passwordOnce")}</Alert>
      <Field label={t("settings.username")}>
        <input className="input w-full font-mono" autoComplete="off" spellCheck={false} value={credentials.username} readOnly />
      </Field>
      <Field label={t("subsonic.password")}>
        <input className="input w-full font-mono" autoComplete="off" spellCheck={false} value={credentials.password} readOnly />
      </Field>
    </Dialog>
  );
}

export function SubsonicSection() {
  const t = useT();
  const qc = useQueryClient();
  const { profiles } = useListeners();
  const query = useQuery({ queryKey, queryFn: api.subsonicSettings });
  const [editing, setEditing] = useState<SubsonicDevice | "new" | null>(null);
  const [credentials, setCredentials] = useState<SubsonicCredentials | null>(null);
  const [revoking, setRevoking] = useState<SubsonicDevice | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey });
  const toggle = useMutation({ mutationFn: api.setSubsonicEnabled, onSuccess: refresh, meta: { inline: true } });
  const revoke = useMutation({
    mutationFn: api.revokeSubsonicDevice,
    onSuccess: async () => {
      await refresh();
      setRevoking(null);
    },
  });
  const serverUrl = new URL(".", document.baseURI).href;
  return (
    <SectionShell
      testId="section-subsonic" scope="shared" related={{ group: "library", section: "privacy" }}
      title={t("settingsNav.subsonic")}
      intro={t("subsonic.intro")}
      effect={t("subsonic.effect")}
    >
      {query.error && <Alert tone="error">{errMsg(query.error)}</Alert>}
      {query.isPending && <Loading />}
      {query.data && (
        <>
          <div className="card space-y-3 p-4">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={query.data.enabled}
                onChange={(event) => toggle.mutate(event.target.checked)}
                disabled={toggle.isPending}
              />
              {t("subsonic.enable")}
            </label>
            {toggle.error && <Alert tone="error">{errMsg(toggle.error)}</Alert>}
            <Field label={t("subsonic.serverUrl")} hint={t.rich("subsonic.serverUrlHelp", { path: <code>{restPath}</code> })}>
              <input className="input w-full font-mono" value={serverUrl} readOnly />
            </Field>
            <p className={muted}>{t("lastfm.subsonic")}</p>
            <Alert tone="warn">{t.rich("subsonic.proxyHelp", { path: <code>{restPath}</code> })}</Alert>
          </div>
          <div className="card space-y-3 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">{t("subsonic.devices")}</h3>
              <Button onClick={() => setEditing("new")}>{t("subsonic.addDevice")}</Button>
            </div>
            <p className={muted}>{t.rich("subsonic.formatHelp", { raw: <code>{rawFormat}</code> })}</p>
            {query.data.devices.length ? (
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {query.data.devices.map((device) => (
                  <li key={device.username} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div className="min-w-0">
                      <p className="wrap-break-word text-sm font-medium">{device.name}</p>
                      <p className="break-words text-sm">{device.profile_id ? profiles.find(row => row.id === device.profile_id)?.name ?? t("listeners.unavailable") : t("listeners.legacy")}</p>
                      <p className={muted}><code>{device.username}</code> · {device.format || t("subsonic.automatic")}</p>
                      <p className={muted}>{t(device.folder_ids ? "subsonic.selectedFolders" : "subsonic.allFolders")}</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" onClick={() => setEditing(device)}>{t("subsonic.editDevice")}</Button>
                      <Button size="sm" variant="danger-ghost" onClick={() => setRevoking(device)}>{t("subsonic.revokeDevice")}</Button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : <p className={muted}>{t("subsonic.noDevices")}</p>}
          </div>
        </>
      )}
      {editing && <DeviceEditor
        device={editing === "new" ? null : editing}
        onClose={() => setEditing(null)}
        onSaved={(created) => {
          setEditing(null);
          setCredentials(created ?? null);
          void refresh();
        }}
      />}
      {credentials && <CredentialsDialog credentials={credentials} onClose={() => setCredentials(null)} />}
      {revoking && <ConfirmDialog
        open
        title={t("subsonic.revokeTitle", { name: revoking.name })}
        message={t("subsonic.revokeHelp")}
        confirmLabel={t("subsonic.revokeDevice")}
        busy={revoke.isPending}
        danger
        onConfirm={() => revoke.mutate(revoking.username)}
        onCancel={() => setRevoking(null)}
      />}
    </SectionShell>
  );
}
