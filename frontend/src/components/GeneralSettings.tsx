import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Field, inputCls } from "./SelectField";
import { toast } from "./Toast";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const EXAMPLES = ["CD1", "CD 2", "Disc 3", "Disk 04", "Disc 1 - Live", "Bonus", "Volume 2"];

export function GeneralSettingsPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const [regex, setRegex] = useState("");
  const [covers, setCovers] = useState("");
  const [processed, setProcessed] = useState("");
  const [auto, setAuto] = useState(false);
  const [examples, setExamples] = useState(EXAMPLES.join("\n"));
  const [test, setTest] = useState<{ ok: boolean; error?: string; results: { name: string; disc: number | null }[] } | null>(null);

  useEffect(() => {
    if (q.data) {
      setRegex(q.data.disc_regex);
      setCovers(q.data.cover_names.join(", "));
      setProcessed(q.data.processed_dir);
      setAuto(q.data.auto_analyze);
    }
  }, [q.data]);

  // live test, debounced
  useEffect(() => {
    const names = examples.split("\n").map((s) => s.trim()).filter(Boolean);
    const t = setTimeout(() => {
      api.testDiscRegex(regex, names).then(setTest).catch((e) => setTest({ ok: false, error: errMsg(e), results: [] }));
    }, 250);
    return () => clearTimeout(t);
  }, [regex, examples]);

  const names = covers.split(",").map((s) => s.trim()).filter(Boolean);
  const save = useMutation({
    mutationFn: () => api.putGeneralSettings({ disc_regex: regex, cover_names: names, processed_dir: processed, auto_analyze: auto }),
    onSuccess: () => {
      toast("Impostazioni salvate");
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  if (!q.data) return <p className="text-sm text-zinc-500">Caricamento…</p>;
  const d = q.data;
  const dirty =
    regex !== d.disc_regex || processed !== d.processed_dir || auto !== d.auto_analyze || JSON.stringify(names) !== JSON.stringify(d.cover_names);

  return (
    <div className="space-y-4" data-testid="general-settings">
      <p className="rounded-md border border-sky-300 bg-sky-50 p-3 text-sm dark:border-sky-800 dark:bg-sky-950/30">
        Le modifiche valgono dal prossimo caricamento di un workspace: un workspace già aperto non viene riscansionato.
      </p>
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Scansione</h2>
        <Field
          label="Regex delle cartelle disco"
          hint="Una sottocartella che corrisponde (senza distinzione maiuscole/minuscole) è un disco dell'album. Deve contenere un gruppo con nome «disc», es. (?P<disc>\d+)."
        >
          <div className="flex gap-2">
            <input
              className={`${inputCls} font-mono ${test && !test.ok ? "!border-red-500" : ""}`}
              value={regex}
              aria-label="Regex disco"
              onChange={(e) => setRegex(e.target.value)}
            />
            <button className="btn" onClick={() => setRegex(d.default_disc_regex)} disabled={regex === d.default_disc_regex}>
              Predefinita
            </button>
          </div>
          {test && !test.ok && <p className="mt-1 text-xs text-red-600">{test.error}</p>}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Nomi di esempio (uno per riga)">
            <textarea className={`${inputCls} h-40 font-mono`} value={examples} onChange={(e) => setExamples(e.target.value)} />
          </Field>
          <div>
            <div className="mb-0.5 text-xs font-medium">Risultato</div>
            <ul className="space-y-0.5 text-sm" data-testid="regex-results">
              {(test?.results ?? []).map((r, i) => (
                <li key={i} className="flex gap-2">
                  <code className="min-w-28">{r.name}</code>
                  {r.disc != null ? (
                    <span className="text-green-700 dark:text-green-400">→ disco {r.disc}</span>
                  ) : (
                    <span className="text-zinc-500">non è un disco</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <Field
          label="Immagini considerate copertina"
          hint="Nomi file senza estensione (jpg, jpeg, png), separati da virgola, in ordine di priorità. Usate quando i file non hanno una copertina incorporata."
        >
          <div className="flex gap-2">
            <input className={`${inputCls} font-mono`} value={covers} aria-label="Nomi copertina" onChange={(e) => setCovers(e.target.value)} />
            <button className="btn" onClick={() => setCovers(d.default_cover_names.join(", "))}>
              Predefiniti
            </button>
          </div>
        </Field>
      </div>
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">Pulizia</h2>
        <Field
          label={`Cartella Processati (dentro «${d.source_name}»)`}
          hint="Gli album esportati vengono spostati qui, mantenendo la struttura relativa al workspace."
        >
          <input className={`${inputCls} max-w-md font-mono`} value={processed} aria-label="Cartella Processati" onChange={(e) => setProcessed(e.target.value)} />
        </Field>
      </div>
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">Analisi</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="auto-analyze" />
          Analizza automaticamente dopo il caricamento
        </label>
        <p className="text-xs text-zinc-500">
          L&apos;analisi spettrale (taglio in frequenza, bit effettivi, autenticità hi-res) legge alcune finestre di ogni brano ed è più pesante
          del controllo di integrità, quindi di default parte solo su richiesta. È un&apos;euristica e non blocca mai l&apos;export.
        </p>
      </div>
      <button className="btn btn-primary" disabled={save.isPending || !dirty || (test !== null && !test.ok)} onClick={() => save.mutate()}>
        Salva
      </button>
    </div>
  );
}
