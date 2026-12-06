import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { BulkAction, BulkPreview } from "../api/types";
import { COMMON_KEYS, formatValues, isValidKey } from "../grid/tags";
import type { TrackActions } from "../hooks/useTrackActions";

export interface BulkSpec {
  action: BulkAction;
  tagKey?: string;
}

const TITLES: Record<BulkAction, string> = {
  set_value: "Imposta valore",
  find_replace: "Cerca e sostituisci",
  case: "Maiuscole/minuscole",
  rename_tag: "Rinomina tag",
  renumber: "Rinumera tracce",
  from_filename: "Tag da nome file",
  totals: "Calcola totali",
};

const inputCls =
  "w-full rounded border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-950";

type P = Record<string, unknown>;

function initial(spec: BulkSpec): P {
  switch (spec.action) {
    case "set_value":
      return { tag: spec.tagKey ?? "", value: "", mode: "overwrite" };
    case "find_replace":
      return { tag: spec.tagKey ?? "*", find: "", replace: "", regex: false, case_sensitive: false };
    case "case":
      return { tags: spec.tagKey ? [spec.tagKey] : ["TITLE"], mode: "title" };
    case "rename_tag":
      return { key: spec.tagKey ?? "", new_key: "" };
    case "renumber":
      return { start: 1, pad: 0, set_total: false, per_disc: true };
    case "from_filename":
      return { pattern: "^(?P<track>\\d+) - (?P<title>.+)$", source: "filename", mode: "only_if_empty" };
    case "totals":
      return { overwrite: false };
  }
}

/** Is the form complete enough to ask the server for a preview? */
function ready(action: BulkAction, p: P): boolean {
  switch (action) {
    case "set_value":
      return isValidKey(String(p.tag ?? ""));
    case "find_replace":
      return String(p.find ?? "") !== "";
    case "case":
      return Array.isArray(p.tags) && p.tags.length > 0;
    case "rename_tag":
      return isValidKey(String(p.new_key ?? "")) && String(p.key ?? "") !== "";
    case "from_filename":
      return String(p.pattern ?? "") !== "";
    default:
      return true;
  }
}

export function BulkDialog({
  spec,
  selectedIds,
  visibleIds,
  keys,
  actions,
  onClose,
}: {
  spec: BulkSpec | null;
  selectedIds: number[];
  visibleIds: number[];
  keys: string[];
  actions: TrackActions;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [p, setP] = useState<P>({});
  const [scope, setScope] = useState<"selected" | "visible">("selected");
  const [preview, setPreview] = useState<BulkPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (spec && !d.open) {
      setP(initial(spec));
      setScope(selectedIds.length > 0 ? "selected" : "visible");
      setPreview(null);
      setError(null);
      d.showModal();
    }
    if (!spec && d.open) d.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec]);

  const ids = scope === "selected" ? selectedIds : visibleIds;
  const set = (patch: P) => setP((prev) => ({ ...prev, ...patch }));
  const action = spec?.action;

  // live preview (debounced)
  const sig = JSON.stringify([action, p, ids]);
  useEffect(() => {
    if (!action || ids.length === 0 || !ready(action, p)) {
      setPreview(null);
      setError(null);
      return;
    }
    let cancelled = false;
    const h = setTimeout(() => {
      api
        .bulkPreview(action, ids, p)
        .then((r) => {
          if (!cancelled) (setPreview(r), setError(null));
        })
        .catch((e: Error) => {
          if (!cancelled) (setPreview(null), setError(e.message));
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(h);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig]);

  const apply = async () => {
    if (!action) return;
    setBusy(true);
    const res = await actions.bulk(action, ids, p);
    setBusy(false);
    if (res) onClose();
  };

  const tagOptions = [...new Set([...keys, ...COMMON_KEYS])];

  let form: React.ReactNode = null;
  if (action === "set_value") {
    form = (
      <>
        <Field label="Tag">
          <input className={inputCls} list="bulk-keys" value={String(p.tag ?? "")} onChange={(e) => set({ tag: e.target.value })} aria-label="Tag" />
        </Field>
        <Field label="Valore (template)">
          <input
            className={inputCls}
            value={String(p.value ?? "")}
            onChange={(e) => set({ value: e.target.value })}
            placeholder="{artist} - {title}"
            aria-label="Valore"
          />
          <Hint>
            Variabili: {"{artist}"}, {"{title}"}, {"{track:02}"}, {"{a|b}"} (fallback), {"{cond?testo}"}. Valore vuoto = rimuove il tag.
          </Hint>
        </Field>
        <Field label="Modalità">
          <select className={inputCls} value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })}>
            <option value="overwrite">Sovrascrivi</option>
            <option value="only_if_empty">Solo se vuoto</option>
          </select>
        </Field>
      </>
    );
  } else if (action === "find_replace") {
    form = (
      <>
        <Field label="Tag">
          <select className={inputCls} value={String(p.tag)} onChange={(e) => set({ tag: e.target.value })} aria-label="Tag">
            <option value="*">Tutti i tag</option>
            {keys.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Cerca">
          <input className={inputCls} value={String(p.find ?? "")} onChange={(e) => set({ find: e.target.value })} aria-label="Cerca" />
        </Field>
        <Field label="Sostituisci con">
          <input className={inputCls} value={String(p.replace ?? "")} onChange={(e) => set({ replace: e.target.value })} aria-label="Sostituisci con" />
          {Boolean(p.regex) && <Hint>Gruppi: $1 oppure \1 (sintassi Python).</Hint>}
        </Field>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={Boolean(p.regex)} onChange={(e) => set({ regex: e.target.checked })} />
            Espressione regolare
          </label>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={Boolean(p.case_sensitive)} onChange={(e) => set({ case_sensitive: e.target.checked })} />
            Maiuscole/minuscole
          </label>
        </div>
      </>
    );
  } else if (action === "case") {
    const sel = new Set(Array.isArray(p.tags) ? (p.tags as string[]) : []);
    const options = [...new Set([...(spec?.tagKey ? [spec.tagKey] : []), "TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", ...keys])];
    form = (
      <>
        <Field label="Campi">
          <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-auto text-sm">
            {options.map((k) => (
              <label key={k} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={sel.has(k)}
                  onChange={(e) => set({ tags: e.target.checked ? [...sel, k] : [...sel].filter((x) => x !== k) })}
                />
                {k}
              </label>
            ))}
          </div>
        </Field>
        <Field label="Modalità">
          <select className={inputCls} value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })} aria-label="Modalità">
            <option value="title">Title Case</option>
            <option value="lower">minuscolo</option>
            <option value="upper">MAIUSCOLO</option>
            <option value="sentence">Frase (prima lettera maiuscola)</option>
          </select>
        </Field>
      </>
    );
  } else if (action === "rename_tag") {
    form = (
      <>
        <Field label="Tag attuale">
          <input className={inputCls} value={String(p.key ?? "")} readOnly />
        </Field>
        <Field label="Nuovo nome">
          <input className={inputCls} list="bulk-keys" value={String(p.new_key ?? "")} onChange={(e) => set({ new_key: e.target.value })} aria-label="Nuovo nome" />
          <Hint>Se esiste già un tag con quel nome i valori vengono uniti.</Hint>
        </Field>
      </>
    );
  } else if (action === "renumber") {
    form = (
      <>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Numero iniziale">
            <input type="number" min={0} className={inputCls} value={Number(p.start)} onChange={(e) => set({ start: Number(e.target.value) })} aria-label="Numero iniziale" />
          </Field>
          <Field label="Cifre (zero-padding)">
            <select className={inputCls} value={Number(p.pad)} onChange={(e) => set({ pad: Number(e.target.value) })} aria-label="Cifre">
              <option value={0}>Nessuno (1, 2, 3)</option>
              <option value={2}>2 cifre (01, 02)</option>
              <option value={3}>3 cifre (001, 002)</option>
            </select>
          </Field>
        </div>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.per_disc)} onChange={(e) => set({ per_disc: e.target.checked })} />
          Riparti da capo per ogni disco
        </label>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.set_total)} onChange={(e) => set({ set_total: e.target.checked })} />
          Imposta anche TRACKTOTAL
        </label>
        <Hint>Segue l'ordine attuale della griglia; ogni album viene numerato separatamente.</Hint>
      </>
    );
  } else if (action === "from_filename") {
    form = (
      <>
        <Field label="Pattern (gruppi nominati)">
          <input className={`${inputCls} font-mono`} value={String(p.pattern ?? "")} onChange={(e) => set({ pattern: e.target.value })} aria-label="Pattern" />
          <Hint>
            Es. {"^(?P<track>\\d+) - (?P<title>.+)$"} — gruppi: disc, track, title, artist, album, albumartist, year; altri nomi diventano tag.
          </Hint>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Applica a">
            <select className={inputCls} value={String(p.source)} onChange={(e) => set({ source: e.target.value })}>
              <option value="filename">Nome file</option>
              <option value="folder">Nome cartella</option>
              <option value="path">Percorso relativo</option>
            </select>
          </Field>
          <Field label="Modalità">
            <select className={inputCls} value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })}>
              <option value="only_if_empty">Solo se vuoto</option>
              <option value="overwrite">Sovrascrivi</option>
            </select>
          </Field>
        </div>
      </>
    );
  } else if (action === "totals") {
    form = (
      <>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.overwrite)} onChange={(e) => set({ overwrite: e.target.checked })} />
          Ricalcola anche se TRACKTOTAL/DISCTOTAL esistono già
        </label>
        <Hint>TRACKTOTAL per disco e DISCTOTAL sono calcolati sull'intero album di ogni traccia.</Hint>
      </>
    );
  }

  const canApply = !busy && !error && ids.length > 0 && (preview?.changed_tracks ?? 0) > 0;

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      className="m-auto w-full max-w-xl rounded-lg border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl backdrop:bg-black/40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
      data-testid="bulk-dialog"
    >
      {spec && (
        <div className="space-y-3 p-5">
          <h2 className="text-lg font-semibold">
            {TITLES[spec.action]}
            {spec.tagKey && spec.action !== "renumber" ? <span className="font-mono text-base text-zinc-500"> · {spec.tagKey}</span> : null}
          </h2>
          <fieldset className="flex flex-wrap gap-4 text-sm" aria-label="Righe">
            <label className="flex items-center gap-1.5">
              <input type="radio" checked={scope === "selected"} disabled={selectedIds.length === 0} onChange={() => setScope("selected")} />
              Righe selezionate ({selectedIds.length})
            </label>
            <label className="flex items-center gap-1.5">
              <input type="radio" checked={scope === "visible"} onChange={() => setScope("visible")} />
              Tutte le righe visibili ({visibleIds.length})
            </label>
          </fieldset>
          {form}
          <datalist id="bulk-keys">
            {tagOptions.map((k) => (
              <option key={k} value={k} />
            ))}
          </datalist>
          <div className="min-h-16 rounded border border-zinc-200 p-2 text-sm dark:border-zinc-700" data-testid="bulk-preview">
            {error ? (
              <span className="text-red-600">{error}</span>
            ) : !preview ? (
              <span className="text-zinc-400">Anteprima: compila i campi.</span>
            ) : (
              <>
                <div className="font-medium">
                  {preview.changed_tracks} {preview.changed_tracks === 1 ? "traccia" : "tracce"} da modificare
                  {action === "find_replace" ? ` · ${preview.matches} occorrenze` : ""}
                </div>
                <ul className="mt-1 max-h-40 space-y-0.5 overflow-auto text-xs">
                  {preview.items.slice(0, 40).map((it) => (
                    <li key={it.track_id}>
                      <span className="text-zinc-500">{it.name}</span>
                      {it.changes.slice(0, 4).map((c) => (
                        <div key={c.key} className="pl-3 font-mono">
                          {c.key}: <span className="text-red-700 line-through dark:text-red-400">{formatValues(c.old) || "∅"}</span>{" "}
                          → <span className="text-green-700 dark:text-green-400">{formatValues(c.new) || "∅"}</span>
                        </div>
                      ))}
                    </li>
                  ))}
                </ul>
                {preview.warnings.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-xs text-amber-700 dark:text-amber-400">
                    {preview.warnings.slice(0, 5).map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>
          <div className="flex justify-end gap-2">
            <button className="btn" onClick={onClose}>
              Annulla
            </button>
            <button className="btn btn-primary" disabled={!canApply} onClick={() => void apply()}>
              Applica
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-500">{label}</div>
      {children}
    </div>
  );
}

function Hint({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-zinc-500">{children}</p>;
}
