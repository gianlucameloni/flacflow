import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Spinner } from "./ui/Spinner";
import { useFormGuard } from "../hooks/useUnsaved";


const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const EXAMPLES = ["CD1", "CD 2", "Disc 3", "Disk 04", "Disc 1 - Live", "Bonus", "Volume 2"];

export function GeneralSettingsPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const [regex, setRegex] = useState("");
  const [covers, setCovers] = useState("");
  const [auto, setAuto] = useState(false);
  const [examples, setExamples] = useState(EXAMPLES.join("\n"));
  const [test, setTest] = useState<{ ok: boolean; error?: string; results: { name: string; disc: number | null }[] } | null>(null);

  useEffect(() => {
    if (q.data) {
      setRegex(q.data.disc_regex);
      setCovers(q.data.cover_names.join(", "));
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
    mutationFn: () => api.putGeneralSettings({ disc_regex: regex, cover_names: names, auto_analyze: auto }),
    onSuccess: () => {
      toast("Impostazioni salvate");
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const d = q.data;
  const dirty = !!d && (regex !== d.disc_regex || auto !== d.auto_analyze || JSON.stringify(names) !== JSON.stringify(d.cover_names));
  useFormGuard({
    id: "general",
    label: "Impostazioni generali",
    dirty,
    saving: save.isPending,
    valid: test === null || test.ok,
    save: () => save.mutateAsync(),
    discard: () => {
      if (!d) return;
      setRegex(d.disc_regex);
      setCovers(d.cover_names.join(", "));
      setAuto(d.auto_analyze);
    },
  });
  if (!d)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );

  return (
    <div className="space-y-4" data-testid="general-settings">
      <Alert tone="info">Le modifiche valgono dal prossimo caricamento di un workspace: un workspace già aperto non viene riscansionato.</Alert>
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Scansione</h2>
        <Field
          label="Regex delle cartelle disco"
          hint="Una sottocartella che corrisponde (senza distinzione maiuscole/minuscole) è un disco dell'album. Deve contenere un gruppo con nome «disc», es. (?P<disc>\d+)."
        >
          <div className="flex gap-2">
            <input
              className={`input font-mono ${test && !test.ok ? "!border-red-500" : ""}`}
              value={regex}
              aria-label="Regex disco"
              onChange={(e) => setRegex(e.target.value)}
            />
            <Button onClick={() => setRegex(d.default_disc_regex)} disabled={regex === d.default_disc_regex}>
              Valori predefiniti
            </Button>
          </div>
          {test && !test.ok && <span className="mt-1 block text-xs text-red-700 dark:text-red-400">{test.error}</span>}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Nomi di esempio (uno per riga)">
            <textarea className={`input h-40 font-mono`} value={examples} onChange={(e) => setExamples(e.target.value)} />
          </Field>
          <div>
            <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">Risultato</div>
            <ul className="space-y-0.5 text-sm" data-testid="regex-results">
              {(test?.results ?? []).map((r, i) => (
                <li key={i} className="flex gap-2">
                  <code className="min-w-28">{r.name}</code>
                  {r.disc != null ? (
                    <span className="text-green-700 dark:text-green-400">→ disco {r.disc}</span>
                  ) : (
                    <span className="text-zinc-500 dark:text-zinc-400">non è un disco</span>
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
            <input className={`input font-mono`} value={covers} aria-label="Nomi copertina" onChange={(e) => setCovers(e.target.value)} />
            <Button onClick={() => setCovers(d.default_cover_names.join(", "))}>Valori predefiniti</Button>
          </div>
        </Field>
      </div>
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">Analisi</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="auto-analyze" />
          Analizza automaticamente dopo il caricamento
        </label>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          L&apos;analisi spettrale (taglio in frequenza, bit effettivi, autenticità hi-res) legge alcune finestre di ogni brano ed è più pesante
          del controllo di integrità, quindi di default parte solo su richiesta. È un&apos;euristica e non blocca mai l&apos;export.
        </p>
      </div>
    </div>
  );
}
