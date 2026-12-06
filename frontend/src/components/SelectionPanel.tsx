import { AudioLines, ChevronDown, List, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { toastUndoable } from "../hooks/useHistory";
import {
  COMMON_KEYS,
  findKey,
  formatBytes,
  formatValues,
  isValidKey,
  lookup,
  needsListEditor,
  parseValues,
} from "../grid/tags";
import { formatDuration, plural } from "../lib";
import { AnalysisCell } from "./AnalysisBadge";
import { CoverPanel } from "./CoverPanel";
import { MultiValueEditor } from "./MultiValueEditor";
import { type Anchor, MenuItem, Popover, anchorOf } from "./Popover";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

const FIELD_ORDER = [
  "TITLE",
  "ARTIST",
  "ALBUMARTIST",
  "ALBUM",
  "DATE",
  "TRACKNUMBER",
  "TRACKTOTAL",
  "DISCNUMBER",
  "DISCTOTAL",
  "GENRE",
];

interface Field {
  key: string;
  /** distinct text values (with "" = tag missing) -> number of selected tracks */
  counts: Map<string, number>;
  /** raw value lists, for the list editor */
  uniform: string[] | null;
}

function buildFields(selected: TrackRow[]): Field[] {
  const spelling = new Map<string, string>();
  for (const t of selected) for (const k of Object.keys(t.tags)) if (!spelling.has(k.toUpperCase())) spelling.set(k.toUpperCase(), k);
  const folded = [...spelling.keys()];
  const rank = (f: string) => {
    const i = FIELD_ORDER.indexOf(f);
    return i >= 0 ? i : FIELD_ORDER.length;
  };
  folded.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  return folded.map((f) => {
    const key = spelling.get(f) as string;
    const counts = new Map<string, number>();
    let first: string[] | undefined;
    let uniform = true;
    selected.forEach((t, i) => {
      const v = lookup(t.tags, key);
      const text = formatValues(v);
      counts.set(text, (counts.get(text) ?? 0) + 1);
      if (i === 0) first = v;
      else if (formatValues(first) !== text) uniform = false;
    });
    return { key, counts, uniform: uniform ? (first ?? []) : null };
  });
}

function FieldRow({
  field,
  selected,
  actions,
}: {
  field: Field;
  selected: TrackRow[];
  actions: TrackActions;
}) {
  const mixed = field.counts.size > 1;
  const current = mixed ? "" : [...field.counts.keys()][0] ?? "";
  const [text, setText] = useState(current);
  const [touched, setTouched] = useState(false);
  const [menu, setMenu] = useState<Anchor | null>(null);
  const [list, setList] = useState<Anchor | null>(null);
  const complex = field.uniform !== null && needsListEditor(field.uniform);
  const ids = selected.map((t) => t.id);
  const qc = useQueryClient();

  const setAll = (values: string[]) =>
    void actions
      .edit(
        ids.map((id) => ({
          track_id: id,
          ops: [values.length ? { op: "set" as const, key: field.key, values } : { op: "remove" as const, key: field.key }],
        })),
        values.length ? `Imposta ${field.key}` : `Rimuovi ${field.key}`,
      )
      .then((ok) => {
        if (ok && values.length === 0) toastUndoable(qc, `«${field.key}» rimosso da ${plural(ids.length, "traccia", "tracce")}`);
      });

  const commit = () => {
    if (!touched || complex) return;
    setTouched(false);
    if (!mixed && text === current) return;
    setAll(parseValues(text));
  };

  return (
    <div className="space-y-0.5" data-testid={`field-${field.key.toUpperCase()}`}>
      <div className="flex items-center justify-between text-xs font-medium text-zinc-700 dark:text-zinc-300">
        <span className="font-mono">{field.key}</span>
        <span className="flex gap-0.5">
          {field.uniform !== null && (
            <Button
              variant="ghost"
              size="sm"
              iconOnly
              icon={List}
              label="Più valori"
              title={`Più valori: editor dei valori di ${field.key}`}
              aria-label={`Valori multipli ${field.key}`}
              aria-haspopup="dialog"
              onClick={(e) => setList(anchorOf(e.currentTarget))}
            />
          )}
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            icon={Trash2}
            className="btn-remove"
            label={`Rimuovi tag ${field.key}`}
            title={`Rimuovi ${field.key} dalle tracce selezionate`}
            onClick={() => setAll([])}
          />
        </span>
      </div>
      <div className="flex gap-1">
        <input
          className="input min-w-0 flex-1"
          value={text}
          readOnly={complex}
          title={complex ? "Valore con «; » al suo interno: usa l'editor valori (Più valori)" : undefined}
          placeholder={mixed ? "‹valori diversi›" : ""}
          aria-label={field.key}
          onChange={(e) => {
            setText(e.target.value);
            setTouched(true);
          }}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            if (e.key === "Escape") {
              setText(current);
              setTouched(false);
              (e.target as HTMLInputElement).blur();
            }
          }}
        />
        {mixed && (
          <Button
            size="sm"
            iconOnly
            icon={ChevronDown}
            label={`Valori distinti ${field.key}`}
            aria-haspopup="menu"
            onClick={(e) => setMenu(anchorOf(e.currentTarget))}
          />
        )}
      </div>
      {menu && (
        <Popover anchor={menu} onClose={() => setMenu(null)} className="min-w-48 max-w-80 py-1" label={`Valori di ${field.key}`}>
          {[...field.counts].map(([v, n]) => (
            <MenuItem
              key={v}
              hint={`×${n}`}
              onClick={() => {
                setMenu(null);
                setAll(parseValues(v));
              }}
            >
              {v === "" ? <i className="text-zinc-500 dark:text-zinc-400">(vuoto)</i> : v}
            </MenuItem>
          ))}
        </Popover>
      )}
      {list && field.uniform && (
        <MultiValueEditor
          anchor={list}
          initial={field.uniform}
          title={`Valori di ${field.key}`}
          onCancel={() => setList(null)}
          onSave={(values) => {
            setList(null);
            setAll(values);
          }}
        />
      )}
    </div>
  );
}

function AnalysisSummary({ track }: { track: TrackRow }) {
  return (
    <div className="pt-1" data-testid="side-analysis">
      <AnalysisCell analysis={track.analysis} />
    </div>
  );
}

function StreamInfo({ selected }: { selected: TrackRow[] }) {
  const formats = new Map<string, number>();
  let dur = 0;
  let size = 0;
  for (const t of selected) {
    const f = `FLAC ${(t.sample_rate / 1000).toFixed(t.sample_rate % 1000 ? 1 : 0)} kHz / ${t.bit_depth} bit · ${t.channels === 2 ? "stereo" : `${t.channels} ch`}`;
    formats.set(f, (formats.get(f) ?? 0) + 1);
    dur += t.duration;
    size += t.size;
  }
  return (
    <div className="space-y-0.5 text-sm" data-testid="stream-info">
      {[...formats].map(([f, n]) => (
        <div key={f}>
          {f}
          {selected.length > 1 && <span className="text-zinc-500 dark:text-zinc-400"> ×{n}</span>}
        </div>
      ))}
      <div className="text-zinc-500 dark:text-zinc-400">
        {formatDuration(dur)}
        {selected.length > 1 ? " totali" : ""} · {formatBytes(size)}
      </div>
      {selected.length === 1 && (
        <div className="break-all font-mono text-xs text-zinc-500 dark:text-zinc-400" title={selected[0]?.rel_path}>
          {selected[0]?.filename}
        </div>
      )}
    </div>
  );
}

/** Side panel of the selection: one field per tag (bulk edit), stream info, covers. */
export function SelectionPanel({
  tracks,
  selection,
  actions,
  knownKeys,
  onSpectrogram,
}: {
  tracks: TrackRow[];
  selection: ReadonlySet<number>;
  actions: TrackActions;
  knownKeys: string[];
  onSpectrogram?: (trackId: number) => void;
}) {
  const selected = useMemo(() => tracks.filter((t) => selection.has(t.id)), [tracks, selection]);
  const fields = useMemo(() => buildFields(selected), [selected]);
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");

  if (selected.length === 0) {
    return (
      <div className="card p-4 text-sm text-zinc-500 dark:text-zinc-400" data-testid="side-panel">
        Seleziona una o più tracce per modificarne i tag, vedere le informazioni sullo stream e gestire le copertine.
      </div>
    );
  }
  const ids = selected.map((t) => t.id);
  const sig = fields.map((f) => `${f.key}=${[...f.counts].map(([v, n]) => `${v}\u0001${n}`).join("\u0002")}`).join("\u0003");
  const options = [...new Set([...COMMON_KEYS, ...knownKeys])];

  const addTag = () => {
    const key = newKey.trim();
    if (!key) return;
    if (!isValidKey(key)) {
      toast("Nome tag non valido: solo ASCII stampabile, senza «=»", "error");
      return;
    }
    const values = parseValues(newValue);
    if (values.length === 0) {
      toast("Indica un valore per il nuovo tag", "error");
      return;
    }
    const exists = selected.some((t) => findKey(t.tags, key) !== undefined);
    void actions
      .edit(ids.map((id) => ({ track_id: id, ops: [{ op: "set" as const, key, values }] })), `Imposta ${key}`)
      .then((ok) => {
        if (ok) {
          setNewKey("");
          setNewValue("");
          if (!exists) toast(`Tag ${key} aggiunto a ${plural(ids.length, "traccia", "tracce")}`);
        }
      });
  };

  return (
    <div className="card space-y-4 p-4" data-testid="side-panel">
      <div className="text-sm font-medium">
        {plural(selected.length, "traccia selezionata", "tracce selezionate")}
      </div>
      <div className="space-y-3" key={sig}>
        {fields.map((f) => (
          <FieldRow key={f.key} field={f} selected={selected} actions={actions} />
        ))}
      </div>
      <div className="space-y-1 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Aggiungi tag</div>
        <div className="flex gap-1">
          <input
            list="side-tag-options"
            className="input w-2/5 min-w-0"
            placeholder="TAG"
            aria-label="Nuovo tag"
            value={newKey}
            onChange={(e) => setNewKey(e.target.value)}
          />
          <input
            className="input min-w-0 flex-1"
            placeholder="valore"
            aria-label="Valore del nuovo tag"
            value={newValue}
            onChange={(e) => setNewValue(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && addTag()}
          />
          <Button iconOnly icon={Plus} label="Aggiungi tag" onClick={addTag} />
        </div>
        <datalist id="side-tag-options">
          {options.map((k) => (
            <option key={k} value={k} />
          ))}
        </datalist>
      </div>
      <div className="space-y-1 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Stream</div>
        <StreamInfo selected={selected} />
        {selected.length === 1 && onSpectrogram && (
          <>
            <AnalysisSummary track={selected[0] as TrackRow} />
            <Button className="mt-1" icon={AudioLines} data-testid="open-spectrogram" onClick={() => onSpectrogram((selected[0] as TrackRow).id)}>
              Spettrogramma
            </Button>
          </>
        )}
      </div>
      <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Copertine</div>
        <CoverPanel selected={selected} actions={actions} />
      </div>
    </div>
  );
}
