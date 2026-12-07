import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileUp } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { ImportMode, ImportPreview, NameDiff } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

function DiffRow({ label, d }: { label: string; d?: NameDiff }) {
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
        {d.rules != null && <span className="font-normal text-zinc-500 dark:text-zinc-400"> · {d.rules} regole nel file</span>}
      </h3>
      {part("text-green-700 dark:text-green-400", "Aggiunti", d.added)}
      {part("text-amber-700 dark:text-amber-400", "Sostituiti", d.replaced)}
      {part("text-red-700 dark:text-red-400", "Rimossi", d.removed)}
      {!d.added.length && !d.replaced.length && !d.removed.length && <div className="text-zinc-500 dark:text-zinc-400">Nessuna voce.</div>}
    </div>
  );
}

function PreviewView({ pv }: { pv: ImportPreview }) {
  const s = pv.sections ?? {};
  return (
    <div className="space-y-3" data-testid="import-preview">
      {(pv.warnings?.length ?? 0) > 0 && (
        <Alert tone="warn" data-testid="import-warnings">
          {pv.warnings!.map((w) => (
            <p key={w}>{w}</p>
          ))}
        </Alert>
      )}
      <DiffRow label="Provider" d={s.providers} />
      {pv.albums_losing_provider ? (
        <p className="text-sm text-red-700 dark:text-red-400">
          {pv.albums_losing_provider} album del workspace aperto resteranno senza provider.
        </p>
      ) : null}
      {s.common && (
        <div className="text-sm">
          <h3 className="font-semibold">Pipeline Comune</h3>
          {s.common.action === "replaced"
            ? `Sostituita: ${s.common.current} → ${s.common.incoming} regole.`
            : "Il file non contiene regole Comuni: quella attuale resta invariata."}
        </div>
      )}
      <DiffRow label="Profili encoder" d={s.encoder_profiles} />
      <DiffRow label="Profili di export" d={s.export_profiles} />
      {s.sanitize_replacements && (
        <div className="text-sm">
          <h3 className="font-semibold">Sanificazione nomi</h3>
          {s.sanitize_replacements.changed.length
            ? `Caratteri modificati: ${s.sanitize_replacements.changed.join(" ")}`
            : "Nessuna modifica."}
        </div>
      )}
      {s.general && (
        <div className="text-sm">
          <h3 className="font-semibold">Generali</h3>
          {s.general.changes.length === 0 && "Nessuna modifica."}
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
  const qc = useQueryClient();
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
      toast("Impostazioni importate");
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
      setReadError(`File non leggibile come JSON: ${errMsg(e)}`);
    }
  };
  const changeMode = (m: ImportMode) => {
    setMode(m);
    if (doc !== null) preview.mutate({ d: doc, m });
  };
  const pv = preview.data;

  return (
    <div className="space-y-4">
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">Esporta impostazioni</h2>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          Un unico file JSON con provider e regole (Comune inclusa), profili encoder e di export, tabella di sanificazione, notifiche, media server e impostazioni generali.
          Utile come backup o per trasferire la configurazione.
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={secrets} onChange={(e) => setSecrets(e.target.checked)} data-testid="include-secrets" />
          Includi i segreti (token delle notifiche, intestazioni dei webhook, password e chiavi dei media server)
        </label>
        {secrets && (
          <Alert tone="warn">Il file conterrà i token in chiaro: conservalo con la stessa cura di una password.</Alert>
        )}
        <a
          className="btn btn-primary self-start"
          href={secrets ? "api/settings/file?include_secrets=true" : "api/settings/file"}
          download
          data-testid="export-settings"
        >
          <Download size={16} aria-hidden /> Scarica impostazioni (JSON)
        </a>
      </div>
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Importa impostazioni</h2>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            aria-label="File impostazioni"
            className="hidden"
            onChange={(e) => void onFile(e.target.files?.[0])}
          />
          <Button icon={FileUp} onClick={() => fileRef.current?.click()}>
            Scegli file…
          </Button>
          <span className="text-sm text-zinc-500 dark:text-zinc-400">{fileName || "Nessun file scelto"}</span>
        </div>
        <fieldset className="space-y-1 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" name="imode" checked={mode === "merge"} onChange={() => changeMode("merge")} />
            <span>
              <strong>Unisci</strong>: aggiunge le voci nuove e sostituisce quelle con lo stesso nome; il resto resta com'è.
            </span>
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" name="imode" checked={mode === "replace"} onChange={() => changeMode("replace")} />
            <span>
              <strong>Sostituisci tutto</strong>: provider, profili e regole non presenti nel file vengono eliminati.
            </span>
          </label>
        </fieldset>
        {readError && <Alert tone="error">{readError}</Alert>}
        {preview.error && <Alert tone="error">{errMsg(preview.error)}</Alert>}
        {pv && !pv.valid && (
          <Alert tone="error" title={`Il file non è valido (${pv.errors.length}):`} data-testid="import-errors">
            <ul className="list-disc pl-5">
              {pv.errors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          </Alert>
        )}
        {pv?.valid && (
          <>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Anteprima — {fileName}</h3>
            <PreviewView pv={pv} />
            <Button variant={mode === "replace" ? "danger-ghost" : "primary"} className="self-start" onClick={() => setConfirm(true)} data-testid="import-confirm">
              {mode === "replace" ? "Sostituisci tutto…" : "Importa…"}
            </Button>
          </>
        )}
      </div>
      <ConfirmDialog
        open={confirm}
        title={mode === "replace" ? "Sostituire tutte le impostazioni?" : "Importare le impostazioni?"}
        message={
          mode === "replace"
            ? "Provider, regole e profili non presenti nel file verranno eliminati. L'operazione è atomica ma non annullabile: esporta prima le impostazioni attuali se vuoi un backup."
            : "Le voci con lo stesso nome verranno sostituite. L'operazione non è annullabile."
        }
        confirmLabel={mode === "replace" ? "Sostituisci tutto" : "Importa"}
        danger={mode === "replace"}
        onConfirm={() => run.mutate()}
        onCancel={() => setConfirm(false)}
      />
    </div>
  );
}
