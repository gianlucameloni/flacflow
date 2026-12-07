import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { AutoOptions, Hints, HintsTest } from "../api/types";
import { regexError } from "./RuleForm";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";

export const hintsInvalid = (h: Hints) =>
  !!regexError(h.file_regex) || !!regexError(h.folder_regex) || !!regexError(h.zip_regex) || h.tags.some((t) => !!regexError(t.regex));

function RegexInput({ label, value, onChange, hint, testId }: { label: string; value: string; onChange: (v: string) => void; hint?: string; testId?: string }) {
  const err = regexError(value);
  return (
    <Field label={label} hint={hint} error={err ? `Regex non valida: ${err}` : undefined}>
      <input className={`input font-mono ${err ? "!border-red-500" : ""}`} value={value} spellCheck={false} data-testid={testId} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

/** Editable detection hints of a provider (DESIGN 14.10). */
export function HintsEditor({ hints, onChange }: { hints: Hints; onChange: (h: Hints) => void }) {
  const setTag = (i: number, patch: Partial<Hints["tags"][number]>) =>
    onChange({ ...hints, tags: hints.tags.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  return (
    <div className="space-y-3" data-testid="hints-editor">
      <div className="space-y-1.5">
        <div className="text-xs font-medium text-zinc-700 dark:text-zinc-300">Tag tipici</div>
        {hints.tags.length === 0 && <p className="text-xs text-zinc-500 dark:text-zinc-400">Nessun tag indicato.</p>}
        {hints.tags.map((t, i) => (
          <div key={i} className="flex flex-wrap items-start gap-2" data-testid="hint-tag">
            <input
              className="input w-40 font-mono"
              value={t.key}
              placeholder="COMMENT (vuoto = qualsiasi)"
              aria-label="Nome del tag"
              onChange={(e) => setTag(i, { key: e.target.value })}
            />
            <div className="min-w-48 flex-1">
              <input
                className={`input font-mono ${regexError(t.regex) ? "!border-red-500" : ""}`}
                value={t.regex}
                placeholder="regex sul valore, es. bandcamp\.com"
                aria-label="Regex del valore"
                spellCheck={false}
                onChange={(e) => setTag(i, { regex: e.target.value })}
              />
              {regexError(t.regex) && <span className="text-xs text-red-700 dark:text-red-400">Regex non valida: {regexError(t.regex)}</span>}
            </div>
            <Button size="sm" variant="danger-ghost" icon={Trash2} aria-label="Rimuovi il tag" onClick={() => onChange({ ...hints, tags: hints.tags.filter((_, j) => j !== i) })} />
          </div>
        ))}
        <Button size="sm" icon={Plus} onClick={() => onChange({ ...hints, tags: [...hints.tags, { key: "", regex: "" }] })} data-testid="hint-add-tag">
          Aggiungi tag
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <RegexInput label="Nomi dei file (regex)" value={hints.file_regex} onChange={(v) => onChange({ ...hints, file_regex: v })} hint="Sul nome senza estensione, es. ^\d+_\d+_" testId="hint-file" />
        <RegexInput label="Percorso dell'album (regex)" value={hints.folder_regex} onChange={(v) => onChange({ ...hints, folder_regex: v })} hint="Sul percorso della cartella nella sorgente" testId="hint-folder" />
        <RegexInput label="Nome dello ZIP (regex)" value={hints.zip_regex} onChange={(v) => onChange({ ...hints, zip_regex: v })} hint="Sul nome del file ZIP, es. ^.+ - .+\.zip$" testId="hint-zip" />
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Pesi: un tag presente in tutti i file vale 0,8, i nomi dei file 0,5 (anche le regole «Tag da percorso» del provider), la cartella e lo ZIP 0,4 ciascuno.
        Gli indizi si combinano; l&apos;assegnazione automatica richiede la soglia e il margine delle Impostazioni generali.
      </p>
    </div>
  );
}

const VERDICT: Record<HintsTest["albums"][number]["verdict"], { label: string; tone: "ok" | "info" | "neutral" | "warn" }> = {
  auto: { label: "Assegnato in automatico", tone: "ok" },
  suggested: { label: "Solo suggerito", tone: "info" },
  other: { label: "Vince un altro provider", tone: "warn" },
  none: { label: "Non riconosciuto", tone: "neutral" },
};

/** «Prova sul workspace corrente»: what the (unsaved) hints would give on the open albums. */
export function HintsTester({ providerId, hints, hasWorkspace }: { providerId: number; hints: Hints; hasWorkspace: boolean }) {
  const test = useMutation({ meta: { inline: true }, mutationFn: () => api.testHints(providerId, hints) });
  return (
    <div className="space-y-2" data-testid="hints-tester">
      <div className="flex items-center gap-2">
        <Button size="sm" disabled={!hasWorkspace || test.isPending || hintsInvalid(hints)} onClick={() => test.mutate()} data-testid="hints-test">
          Prova sul workspace corrente
        </Button>
        {!hasWorkspace && <span className="text-xs text-zinc-500 dark:text-zinc-400">Apri un workspace per provare gli indizi.</span>}
      </div>
      {test.error && <Alert tone="error">{test.error.message}</Alert>}
      {test.data && (
        <div className="space-y-1">
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Soglia {test.data.threshold}, margine {test.data.margin}. Gli indizi non ancora salvati sono già inclusi.
          </p>
          <ul className="divide-y divide-zinc-100 rounded border border-zinc-200 text-sm dark:divide-zinc-800 dark:border-zinc-800">
            {test.data.albums.map((a) => (
              <li key={a.album_id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 px-2 py-1" data-testid="hints-test-row">
                <span className="min-w-0 flex-1 truncate" title={a.name}>{a.name}</span>
                <span className="tabular-nums text-xs">{Math.round(a.score * 100)}%</span>
                <Badge tone={VERDICT[a.verdict].tone}>{VERDICT[a.verdict].label}</Badge>
                {a.verdict === "other" && a.winner_name && <span className="text-xs text-zinc-500 dark:text-zinc-400">{a.winner_name}</span>}
                {a.reason && <span className="text-xs text-zinc-500 dark:text-zinc-400">{a.reason}</span>}
              </li>
            ))}
            {test.data.albums.length === 0 && <li className="px-2 py-1 text-xs text-zinc-500 dark:text-zinc-400">Nessun album nel workspace.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Automatic mode of a provider (DESIGN 14.11). */
export function AutoModeEditor({ auto, onChange }: { auto: AutoOptions; onChange: (a: AutoOptions) => void }) {
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const list = profiles.data ?? [];
  const archive = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const noArchive = auto.cleanup === "archive" && !!archive.data && !archive.data.archive_dir;
  return (
    <div className="space-y-3" data-testid="auto-mode">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={auto.enabled} onChange={(e) => onChange({ ...auto, enabled: e.target.checked })} data-testid="auto-enabled" />
        Elabora in automatico i nuovi acquisti riconosciuti con certezza come questo provider
      </label>
      <div className={`grid gap-3 sm:grid-cols-2 ${auto.enabled ? "" : "opacity-60"}`}>
        <Field label="Profilo di export" hint="Se non scegli un profilo si usa il primo della lista.">
          <select className="select" value={auto.export_profile_id ?? ""} aria-label="Profilo di export automatico" data-testid="auto-profile" onChange={(e) => onChange({ ...auto, export_profile_id: e.target.value === "" ? null : Number(e.target.value) })}>
            <option value="">Il primo profilo</option>
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Pulizia dopo l'export" hint="L'eliminazione degli originali non è disponibile in automatico.">
          <select className="select" value={auto.cleanup} aria-label="Pulizia automatica" data-testid="auto-cleanup" onChange={(e) => onChange({ ...auto, cleanup: e.target.value as AutoOptions["cleanup"] })}>
            <option value="keep">Lascia gli originali dove sono</option>
            <option value="archive">Archivia gli originali</option>
          </select>
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={auto.allow_warnings} onChange={(e) => onChange({ ...auto, allow_warnings: e.target.checked })} data-testid="auto-warnings" />
        Esporta anche se ci sono avvisi (gli errori fermano sempre l&apos;elaborazione)
      </label>
      {noArchive && <Alert tone="warn">Nessuna cartella d&apos;archivio configurata (Impostazioni › Generali): l&apos;elaborazione si fermerà prima della pulizia.</Alert>}
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Il lavoro avviene in un workspace interno, separato dal tuo: integrità, regole del provider e Comune, validazione, export con verifica e pulizia.
        Non sovrascrive mai: un percorso già occupato, un errore o un avviso non permesso fermano tutto senza toccare nulla e l&apos;acquisto resta
        nella campanella con il motivo («Richiede intervento»). Se hai un workspace aperto, i lavori restano in coda finché lo chiudi.
      </p>
    </div>
  );
}
