import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileUp } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { ImportMode, ImportPreview, NameDiff } from "../api/types";
import { usePlayer } from "./Player";
import { Dialog } from "./ui/Dialog";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

function DiffRow({ label, d }: { label: string; d?: NameDiff }) {
  const t = useT();
  if (!d) return null;
  const part = (cls: string, title: string, names: string[]) =>
    names.length > 0 && (
      <div>
        <span className={`font-medium ${cls}`}>{title}</span> ({names.length}): {names.join(", ")}
      </div>
    );
  return (
    <div className="space-y-0.5 text-sm">
      <h3 className="font-semibold">
        {label}
        {d.rules != null && <span className="font-normal text-zinc-500 dark:text-zinc-400"> · {t("settings.rulesInFile", { n: d.rules })}</span>}
      </h3>
      {part("text-green-700 dark:text-green-400", t("settings.added"), d.added)}
      {part("text-amber-700 dark:text-amber-400", t("settings.replaced"), d.replaced)}
      {part("text-red-700 dark:text-red-400", t("settings.removed"), d.removed)}
      {!d.added.length && !d.replaced.length && !d.removed.length && <div className="text-zinc-500 dark:text-zinc-400">{t("settings.noEntries")}</div>}
    </div>
  );
}

function PreviewView({ pv }: { pv: ImportPreview }) {
  const t = useT();
  const s = pv.sections ?? {};
  return (
    <div className="space-y-3" data-testid="import-preview">
      {(pv.warnings?.length ?? 0) > 0 && (
        <Alert tone="warn" data-testid="import-warnings">
          {pv.warnings!.map((w, i) => (
            <p key={i}>{t.msg(w)}</p>
          ))}
        </Alert>
      )}
      <DiffRow label={t("common.provider")} d={s.providers} />
      {pv.albums_losing_provider ? (
        <p className="text-sm text-red-700 dark:text-red-400">
          {t("settings.albumsLosingProvider", { n: pv.albums_losing_provider })}
        </p>
      ) : null}
      {s.common && (
        <div className="text-sm">
          <h3 className="font-semibold">{t("settings.commonRules")}</h3>
          {s.common.action === "replaced"
            ? t("settings.commonReplaced", { current: s.common.current, incoming: s.common.incoming })
            : t("settings.theFileContains")}
        </div>
      )}
      <DiffRow label={t("eqStore.title")} d={s.eq_presets} />
      <DiffRow label={t("settings.encoderProfiles")} d={s.encoder_profiles} />
      <DiffRow label={t("common.exportProfiles")} d={s.export_profiles} />
      <DiffRow label={t("hooks.title")} d={s.hooks} />
      <DiffRow label={t("reset.notifications")} d={s.notifications} />
      <DiffRow label={t("reset.media")} d={s.media_servers} />
      {s.sanitize_replacements && (
        <div className="text-sm">
          <h3 className="font-semibold">{t("common.nameSanitisation")}</h3>
          {s.sanitize_replacements.changed.length
            ? t("settings.changedChars", { list: s.sanitize_replacements.changed.join(" ") })
            : t("common.noChanges")}
        </div>
      )}
      {s.general && (
        <div className="text-sm">
          <h3 className="font-semibold">{t("settings.general")}</h3>
          {s.general.changes.length === 0 && t("common.noChanges")}
          {s.general.changes.map((c) => (
            <div key={c.key}>
              <code>{c.key}</code>: <code>{JSON.stringify(c.old)}</code> → <code>{JSON.stringify(c.new)}</code>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SettingsFilePanel() {
  const t = useT();
  const qc = useQueryClient();
  const player = usePlayer();
  const fileRef = useRef<HTMLInputElement>(null);
  const [doc, setDoc] = useState<unknown>(null);
  const [fileName, setFileName] = useState("");
  const [mode, setMode] = useState<ImportMode>("merge");
  const [secrets, setSecrets] = useState(false);
  const [readError, setReadError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);

  const preview = useMutation({ meta: { inline: true }, mutationFn: (v: { d: unknown; m: ImportMode }) => api.previewSettingsImport(v.d, v.m) });
  const run = useMutation({
    mutationFn: () => api.importSettings(doc, mode),
    onSuccess: () => {
      if (preview.data?.sections?.eq_presets) {
        player.setListenMode("normal");
        player.setEqSettings({ ...player.eqSettings, enabled: false });
      }
      toast(t("settings.settingsImported"));
      setConfirm(false);
      setDoc(null);
      setFileName("");
      preview.reset();
      void qc.invalidateQueries();
    },
    onError: (e) => {
      setConfirm(false);
      toast(errMsg(e), "error");
    },
  });

  const onFile = async (f: File | undefined) => {
    setReadError(null);
    preview.reset();
    setDoc(null);
    if (!f) return;
    setFileName(f.name);
    try {
      const parsed: unknown = JSON.parse(await f.text());
      setDoc(parsed);
      preview.mutate({ d: parsed, m: mode });
    } catch (e) {
      setReadError(t("settings.notReadableJson", { message: errMsg(e) }));
    }
  };
  const changeMode = (m: ImportMode) => {
    setMode(m);
    if (doc !== null) preview.mutate({ d: doc, m });
  };
  const pv = preview.data;
  // «Sostituisci tutto» says what it takes away, from the preview of this very file (e.g. "3 provider, 2 profili di export")
  const sec = pv?.sections;
  const removalText = [
    sec?.providers?.removed.length ? t("settingsSec.nProviders", { n: sec.providers.removed.length }) : "",
    sec?.export_profiles?.removed.length ? t("settingsSec.nExportProfiles", { n: sec.export_profiles.removed.length }) : "",
    sec?.encoder_profiles?.removed.length ? t("settingsSec.nEncoderProfiles", { n: sec.encoder_profiles.removed.length }) : "",
    sec?.eq_presets?.removed.length ? t("eqStore.removed", { n: sec.eq_presets.removed.length }) : "",
    sec?.hooks?.removed.length ? t("settingsSec.nHooks", { n: sec.hooks.removed.length }) : "",
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="space-y-4">
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">{t("settings.exportSettings")}</h2>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {t("settings.aSingleJson")}
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={secrets} onChange={(e) => setSecrets(e.target.checked)} data-testid="include-secrets" />
          {t("settings.includeSecretsNotification")}
        </label>
        {secrets && (
          <Alert tone="warn">{t("settings.theFileWill")}</Alert>
        )}
        <a
          className="btn btn-primary self-start"
          href={secrets ? "api/settings/file?include_secrets=true" : "api/settings/file"}
          download
          data-testid="export-settings"
        >
          <Download size={16} aria-hidden /> {t("settings.downloadSettingsJson")}
        </a>
      </div>
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t("settings.importSettings")}</h2>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            aria-label={t("settings.settingsFile")}
            className="hidden"
            onChange={(e) => void onFile(e.target.files?.[0])}
          />
          <Button icon={FileUp} onClick={() => fileRef.current?.click()}>
            {t("common.chooseFile")}
          </Button>
          <span className="text-sm text-zinc-500 dark:text-zinc-400">{fileName || t("settings.noFileChosen")}</span>
        </div>
        <fieldset className="space-y-1 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" name="imode" checked={mode === "merge"} onChange={() => changeMode("merge")} />
            <span>
              {t.rich("settings.mergeHelp", { name: <strong>{t("settings.merge")}</strong> })}
            </span>
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" name="imode" checked={mode === "replace"} onChange={() => changeMode("replace")} />
            <span>
              {t.rich("settings.replaceHelp", { name: <strong>{t("settings.replaceAll")}</strong> })}
            </span>
          </label>
        </fieldset>
        {readError && <Alert tone="error">{readError}</Alert>}
        {preview.error && <Alert tone="error">{errMsg(preview.error)}</Alert>}
        {pv && !pv.valid && (
          <Alert tone="error" title={t("settings.fileInvalid", { n: pv.errors.length })} data-testid="import-errors">
            <ul className="list-disc pl-5">
              {pv.errors.map((e, i) => (
                <li key={i}>{t.msg(e)}</li>
              ))}
            </ul>
          </Alert>
        )}
        {pv?.valid && (
          <>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("settings.previewFile", { name: fileName })}</h3>
            <PreviewView pv={pv} />
            <Button variant={mode === "replace" ? "danger-ghost" : "primary"} className="self-start" onClick={() => setConfirm(true)} data-testid="import-confirm">
              {mode === "replace" ? t("settings.replaceAll2") : t("settings.import")}
            </Button>
          </>
        )}
      </div>
      <RestoreDefaults />
      <ConfirmDialog
        open={confirm}
        title={mode === "replace" ? t("settings.replaceAllSettings") : t("settings.importTheSettings")}
        message={mode === "replace" ? `${removalText ? `${t("settingsSec.replaceRemoves", { list: removalText })} ` : ""}${t("settings.providersRulesAnd")}` : t("settings.entriesWithThe")}
        confirmLabel={mode === "replace" ? t("settings.replaceAll") : t("settings.import2")}
        enterPrimary={mode !== "replace"}
        danger={mode === "replace"}
        onConfirm={() => run.mutate()}
        onCancel={() => setConfirm(false)}
      />
    </div>
  );
}

function RestoreDefaults() {
  const t = useT();
  const [confirm, setConfirm] = useState(false);
  const [localError, setLocalError] = useState(false);
  const preview = useMutation({ mutationFn: api.previewReset, meta: { inline: true } });
  const reset = useMutation({
    mutationFn: api.resetSettings,
    meta: { inline: true },
    onSettled: () => setConfirm(false),
    onSuccess: () => {
      // Keep local playlists, listening data, private listening choices and player paths.
      try {
        const preferences = [
          "lang", "theme", "archiveCopyOnly", "cleanupMode", "compareSource", "exportAdvanced",
          "exportAlbumFolderSuffixes", "exportProfile", "firstExportGuideDismissed", "grid", "groupByAlbum",
          "hint", "intlImportPrompt", "library.browse", "library.matrix", "panelAutoOpen", "panelOpen",
          "phoneFolderNotice", "picker", "player.repeat", "player.shuffle", "player.replaygain",
          "player.eqPresets", "reviewStrip", "settingsTab", "showAlbumHeaders", "workspaceOutputs", "workspaceViews",
        ];
        for (const key of Object.keys(localStorage)) {
          if (preferences.some((p) => key === `flacflow.${p}` || key.startsWith(`flacflow.${p}.`))) localStorage.removeItem(key);
        }
      } catch {
        setLocalError(true);
      }
    },
  });
  const plan = preview.data;
  if (reset.data) return (
    <Dialog open title={t("reset.title")} onClose={() => window.location.reload()} size="sm">
      <p>{t("reset.done", { name: reset.data.backup })}</p>
      {localError && <Alert tone="warn">{t("reset.localError")}</Alert>}
      <Button variant="primary" onClick={() => window.location.reload()}>{t("reset.reload")}</Button>
    </Dialog>
  );
  return (
    <section className="space-y-3 border-t border-zinc-300 pt-5 text-sm dark:border-zinc-700">
      <h3 className="font-semibold">{t("reset.title")}</h3>
      <p>{t("reset.scope")}</p>
      <Button disabled={preview.isPending || reset.isPending} onClick={() => { reset.reset(); preview.mutate(); }} data-testid="reset-preview">
        {t("reset.preview")}
      </Button>
      {(preview.error || reset.error) && <Alert tone="error">{errMsg(preview.error ?? reset.error)}</Alert>}
      {plan && !reset.error && (
        <div className="space-y-3 wrap-anywhere">
          <Alert tone="warn">{t("reset.extra")}</Alert>
          <PreviewView pv={plan} />
          {[[t("reset.paths"), plan.paths], [t("reset.devices"), plan.devices], [t("reset.auto"), plan.automatic]].map(([label, names]) =>
            Array.isArray(names) && names.length > 0 && <div key={String(label)}><h4 className="font-semibold">{label}</h4>{names.join(", ")}</div>)}
          <Button variant="danger-ghost" onClick={() => setConfirm(true)} data-testid="reset-confirm">{t("reset.title")}</Button>
          <ConfirmDialog open={confirm} danger busy={reset.isPending} title={t("reset.confirm")} message={t("reset.backup")}
            confirmLabel={t("reset.title")} onConfirm={() => reset.mutate(plan.token)} onCancel={() => setConfirm(false)} />
        </div>
      )}
    </section>
  );
}
