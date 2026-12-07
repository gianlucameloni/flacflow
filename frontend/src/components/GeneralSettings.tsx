import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Folder } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { ExportFolderPicker } from "./ExportFolderPicker";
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
  const [archiveDir, setArchiveDir] = useState("");
  const [interval, setIntervalMin] = useState("5");
  const [threshold, setThreshold] = useState("0.7");
  const [margin, setMargin] = useState("0.2");
  const [picking, setPicking] = useState(false);
  const [examples, setExamples] = useState(EXAMPLES.join("\n"));
  const [test, setTest] = useState<{ ok: boolean; error?: string; results: { name: string; disc: number | null }[] } | null>(null);

  useEffect(() => {
    if (q.data) {
      setRegex(q.data.disc_regex);
      setCovers(q.data.cover_names.join(", "));
      setAuto(q.data.auto_analyze);
      setArchiveDir(q.data.archive_dir);
      setIntervalMin(String(q.data.purchases_interval_min));
      setThreshold(String(q.data.detect_threshold));
      setMargin(String(q.data.detect_margin));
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

  const intervalNum = /^\d+$/.test(interval.trim()) ? Number(interval.trim()) : NaN;
  const intervalOk = Number.isInteger(intervalNum) && intervalNum >= 0 && intervalNum <= 1440;
  const frac = (v: string) => {
    const n = Number(v.replace(",", "."));
    return v.trim() !== "" && n > 0 && n <= 1 ? n : NaN;
  };
  const thrNum = frac(threshold);
  const marginNum = frac(margin);
  const detectOk = !Number.isNaN(thrNum) && !Number.isNaN(marginNum);
  const names = covers.split(",").map((s) => s.trim()).filter(Boolean);
  const save = useMutation({
    mutationFn: () => api.putGeneralSettings({ disc_regex: regex, cover_names: names, auto_analyze: auto, archive_dir: archiveDir.trim(), purchases_interval_min: intervalOk ? intervalNum : undefined, detect_threshold: detectOk ? thrNum : undefined, detect_margin: detectOk ? marginNum : undefined }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      toast("Impostazioni salvate");
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
      void qc.invalidateQueries({ queryKey: ["cleanup-preview"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const d = q.data;
  const dirty = !!d && (regex !== d.disc_regex || auto !== d.auto_analyze || archiveDir.trim() !== d.archive_dir || (intervalOk && intervalNum !== d.purchases_interval_min) || (detectOk && (thrNum !== d.detect_threshold || marginNum !== d.detect_margin)) || JSON.stringify(names) !== JSON.stringify(d.cover_names));
  useFormGuard({
    id: "general",
    label: "Impostazioni generali",
    dirty,
    saving: save.isPending,
    valid: (test === null || test.ok) && intervalOk && detectOk,
    save: () => save.mutateAsync(),
    discard: () => {
      if (!d) return;
      setRegex(d.disc_regex);
      setCovers(d.cover_names.join(", "));
      setAuto(d.auto_analyze);
      setArchiveDir(d.archive_dir);
      setIntervalMin(String(d.purchases_interval_min));
      setThreshold(String(d.detect_threshold));
      setMargin(String(d.detect_margin));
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
          <div className="flex items-center gap-2">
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
          <div className="flex items-center gap-2">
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
      <div className="card space-y-3 p-4" data-testid="purchases-settings">
        <h2 className="text-lg font-semibold">Nuovi acquisti</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          FlacFlow guarda ogni tanto i primi due livelli della cartella sorgente e segnala nell&apos;intestazione le cartelle e gli ZIP con FLAC
          da processare: ciò che è nella sorgente è da processare, finché la pulizia non lo archivia o lo elimina. Non ricorda nulla tra un
          riavvio e l&apos;altro (dopo un riavvio manda una sola notifica riassuntiva). Legge soltanto l&apos;elenco dei file e non modifica mai la sorgente.
        </p>
        <Field
          label="Controlla ogni (minuti)"
          hint={`0 = controllo automatico spento: resta il pulsante «Controlla ora». Predefinito: ${d.default_purchases_interval_min}.`}
          error={intervalOk ? undefined : "Indica un numero intero di minuti da 0 a 1440"}
        >
          <input
            className="input w-28 tabular-nums"
            inputMode="numeric"
            value={interval}
            data-testid="purchases-interval"
            aria-label="Intervallo di controllo dei nuovi acquisti, in minuti"
            onChange={(e) => setIntervalMin(e.target.value)}
          />
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="detect-settings">
        <h2 className="text-lg font-semibold">Riconoscimento del provider</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          Ogni indizio del provider (tag, nomi dei file, cartella, nome dello ZIP) dà un punteggio da 0 a 1; più indizi si sommano. Al caricamento
          il provider si assegna da solo se il punteggio raggiunge la soglia e supera quello del secondo di almeno il margine. Altrimenti resta un
          suggerimento da confermare. La modalità automatica agisce solo sui provider riconosciuti così.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label="Soglia"
            hint={`Punteggio minimo per l'assegnazione automatica (0 escluso, massimo 1). Predefinita: ${d.default_detect_threshold}. Un tag tipico presente in tutti i file vale 0,8; i soli nomi dei file valgono al massimo 0,5.`}
            error={Number.isNaN(thrNum) ? "Indica un numero tra 0 e 1" : undefined}
          >
            <input className="input w-28 tabular-nums" inputMode="decimal" value={threshold} aria-label="Soglia di riconoscimento" data-testid="detect-threshold" onChange={(e) => setThreshold(e.target.value)} />
          </Field>
          <Field
            label="Margine sul secondo"
            hint={`Distacco minimo dal secondo provider. Predefinito: ${d.default_detect_margin}. Due provider alla pari non vengono mai assegnati.`}
            error={Number.isNaN(marginNum) ? "Indica un numero tra 0 e 1" : undefined}
          >
            <input className="input w-28 tabular-nums" inputMode="decimal" value={margin} aria-label="Margine di riconoscimento" data-testid="detect-margin" onChange={(e) => setMargin(e.target.value)} />
          </Field>
        </div>
      </div>
      <div className="card space-y-3 p-4" data-testid="archive-settings">
        <h2 className="text-lg font-semibold">Archivio degli originali</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          «Archivia originali» (Pulisci workspace) sposta gli acquisti già esportati in questa cartella, così come sono arrivati, invece di
          eliminarli. La struttura relativa al workspace resta la stessa; se il nome esiste già si aggiunge «(2)».
        </p>
        {d.archive_roots.length === 0 ? (
          <Alert tone="info" data-testid="archive-no-roots">
            Nessuna radice d&apos;archivio configurata. Monta un volume dedicato (es. <code>/mnt/user/Music/Originali:/archive</code>) e imposta{" "}
            <code>FLACFLOW_ARCHIVE_ROOTS=/archive</code>.
          </Alert>
        ) : (
          <>
            {d.archive_roots.map((r) => (
              <Alert key={r.path} tone={r.error ? "error" : "info"}>
                <span className="font-mono">{r.path}</span>: {r.error ?? "radice d'archivio disponibile"}
              </Alert>
            ))}
            {d.archive_error && <Alert tone="error" data-testid="archive-error">La cartella impostata non è più utilizzabile: {d.archive_error}</Alert>}
            <Field label="Cartella d'archivio" hint="Vuoto = archiviazione non configurata. Deve stare dentro una radice d'archivio e fuori da sorgente, configurazione, workspace e cartelle di export.">
              <div className="flex gap-2">
                <input
                  className="input font-mono"
                  spellCheck={false}
                  value={archiveDir}
                  data-testid="archive-dir"
                  aria-label="Cartella d'archivio"
                  placeholder="Non configurata"
                  onChange={(e) => setArchiveDir(e.target.value)}
                />
                <Button className="whitespace-nowrap" icon={Folder} data-testid="pick-archive" onClick={() => setPicking(true)}>
                  Sfoglia…
                </Button>
                <Button onClick={() => setArchiveDir("")} disabled={archiveDir === ""}>
                  Nessuna
                </Button>
              </div>
            </Field>
          </>
        )}
      </div>
      <ExportFolderPicker
        open={picking}
        kind="archive"
        initial={archiveDir}
        title="Cartella d'archivio"
        onCancel={() => setPicking(false)}
        onPick={(p) => {
          setArchiveDir(p);
          setPicking(false);
        }}
      />
    </div>
  );
}
