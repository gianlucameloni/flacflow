import { ArrowDown, ArrowUp, ChevronDown, Columns3, Plus, Wrench } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type { TrackRow } from "../api/types";
import { COMMON_KEYS, FIXED_LABELS, isValidKey, unionKeys } from "../grid/tags";
import { usePersistentState } from "../hooks/usePersistentState";
import { useTrackActions } from "../hooks/useTrackActions";
import { MergeDialog, MoveDialog } from "./AlbumDialogs";
import { BulkDialog, type BulkSpec } from "./BulkDialog";
import { Popover, MenuHeading, MenuItem, MenuSep, anchorOf, type Anchor } from "./Popover";
import { SelectionPanel } from "./SelectionPanel";
import { SpectrogramDialog } from "./SpectrogramDialog";
import { plural } from "../lib";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import {
  EMPTY_LAYOUT,
  type GridLayout,
  type GridMode,
  TrackGrid,
  defaultColumnIds,
  isColumnHidden,
  orderedColumnIds,
  tagColId,
  withHidden,
} from "./TrackGrid";
import { UndoRedo } from "./UndoRedo";

function columnLabel(id: string, key?: string): string {
  if (key !== undefined) return FIXED_LABELS[key.toUpperCase()] ?? key;
  return { _cover: "Copertina", _file: "File", _album: "Album", _path: "Percorso", _integrity: "Integrità", _analysis: "Analisi" }[id] ?? id;
}

/**
 * The tag-grid workbench shared by the album page and the all-tracks view: toolbar (tools,
 * columns, undo/redo), the editable grid and the selection side panel. The pages own the
 * selection and the data; everything else (layout persistence, dialogs, edits) lives here.
 */
export function TrackWorkbench({
  tracks,
  allTracks,
  mode,
  groupByAlbum,
  showAlbumHeaders,
  selection,
  onSelectionChange,
  toolbar,
}: {
  tracks: TrackRow[];
  /** unfiltered data (selection pruning, known tag keys) */
  allTracks: TrackRow[];
  mode: GridMode;
  groupByAlbum?: boolean;
  showAlbumHeaders?: boolean;
  selection: ReadonlySet<number>;
  onSelectionChange: (next: Set<number>) => void;
  toolbar?: ReactNode;
}) {
  const actions = useTrackActions();
  const [layout, setLayout] = usePersistentState<GridLayout>(`flacflow.grid.layout.${mode}`, EMPTY_LAYOUT);
  const orderRef = useRef<number[]>([]);
  const [bulk, setBulk] = useState<{ spec: BulkSpec; selectedIds: number[]; visibleIds: number[] } | null>(null);
  const [menu, setMenu] = useState<{ kind: "tools" | "columns" | "add"; anchor: Anchor } | null>(null);
  const [moveIds, setMoveIds] = useState<number[] | null>(null);
  const [spectroId, setSpectroId] = useState<number | null>(null);
  const [mergeIds, setMergeIds] = useState<number[] | null>(null);
  const [newCol, setNewCol] = useState("");

  const knownKeys = useMemo(() => unionKeys(allTracks), [allTracks]);

  // drop selected ids that no longer exist (undo of a move, workspace changes...)
  useEffect(() => {
    const ids = new Set(allTracks.map((t) => t.id));
    const kept = [...selection].filter((id) => ids.has(id));
    if (kept.length !== selection.size) onSelectionChange(new Set(kept));
  }, [allTracks, selection, onSelectionChange]);

  const selectedOrdered = (): number[] => {
    const order = orderRef.current.length ? orderRef.current : tracks.map((t) => t.id);
    return order.filter((id) => selection.has(id));
  };
  const visibleOrdered = (): number[] => (orderRef.current.length ? orderRef.current : tracks.map((t) => t.id));
  const openBulk = (spec: BulkSpec) =>
    setBulk({ spec, selectedIds: selectedOrdered(), visibleIds: visibleOrdered() });

  const defs = defaultColumnIds(mode, knownKeys, layout.custom);
  const order = orderedColumnIds(layout, defs.map((d) => d.id));
  const defById = new Map(defs.map((d) => [d.id, d]));

  const setHidden = (id: string, hidden: boolean) => setLayout({ ...withHidden(layout, id, hidden), order });
  const shift = (id: string, dir: -1 | 1) => {
    const i = order.indexOf(id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= order.length) return;
    const next = [...order];
    [next[i], next[j]] = [next[j] as string, next[i] as string];
    setLayout({ ...layout, order: next });
  };

  const addColumn = () => {
    const key = newCol.trim();
    if (!key) return;
    if (!isValidKey(key)) {
      toast("Nome tag non valido: solo ASCII stampabile, senza «=»", "error");
      return;
    }
    const id = tagColId(key);
    const exists = defById.has(id);
    setLayout({
      ...layout,
      order,
      custom: exists ? layout.custom : [...layout.custom, key],
      hidden: layout.hidden.filter((h) => h !== id),
    });
    setNewCol("");
    setMenu(null);
    toast(exists ? `Colonna ${key} mostrata` : `Colonna ${key} aggiunta: modifica una cella per creare il tag`);
  };

  const albumIdsOfSelection = (): number[] => [
    ...new Set(allTracks.filter((t) => selection.has(t.id)).map((t) => t.album_id)),
  ];
  const nSel = selection.size;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {toolbar}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Button icon={Wrench} data-testid="tools-button" aria-haspopup="menu" onClick={(e) => setMenu({ kind: "tools", anchor: anchorOf(e.currentTarget) })}>
            Strumenti <ChevronDown size={14} aria-hidden />
          </Button>
          <Button icon={Plus} data-testid="add-column-button" aria-haspopup="menu" onClick={(e) => setMenu({ kind: "add", anchor: anchorOf(e.currentTarget) })}>
            Colonna
          </Button>
          <Button icon={Columns3} data-testid="columns-button" aria-haspopup="menu" onClick={(e) => setMenu({ kind: "columns", anchor: anchorOf(e.currentTarget) })}>
            Colonne <ChevronDown size={14} aria-hidden />
          </Button>
          <UndoRedo />
        </div>
      </div>

      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <TrackGrid
            tracks={tracks}
            mode={mode}
            groupByAlbum={groupByAlbum}
            showAlbumHeaders={showAlbumHeaders}
            selection={selection}
            onSelectionChange={onSelectionChange}
            actions={actions}
            layout={layout}
            onLayoutChange={setLayout}
            onColumnAction={(action, tagKey) => openBulk({ action, tagKey })}
            onRowAction={(a) => a === "move" && setMoveIds(selectedOrdered())}
            onSpectrogram={setSpectroId}
            onOrder={(ids) => {
              orderRef.current = ids;
            }}
          />
        </div>
        <aside className="w-80 shrink-0 xl:w-96">
          <SelectionPanel tracks={allTracks} selection={selection} actions={actions} knownKeys={knownKeys} onSpectrogram={setSpectroId} />
        </aside>
      </div>

      <SpectrogramDialog track={allTracks.find((t) => t.id === spectroId) ?? null} onClose={() => setSpectroId(null)} />

      {menu?.kind === "tools" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="min-w-64 py-1" label="Strumenti">
          <MenuHeading>{nSel > 0 ? `Su ${plural(nSel, "traccia selezionata", "tracce selezionate")}` : "Su tutte le righe visibili"}</MenuHeading>
          {(
            [
              ["renumber", "Rinumera tracce…"],
              ["from_filename", "Tag da nome file…"],
              ["case", "Maiuscole/minuscole…"],
              ["totals", "Calcola totali…"],
            ] as const
          ).map(([action, text]) => (
            <MenuItem
              key={action}
              onClick={() => {
                setMenu(null);
                openBulk({ action });
              }}
            >
              {text}
            </MenuItem>
          ))}
          <MenuSep />
          <MenuHeading>Album</MenuHeading>
          <MenuItem
            disabled={nSel === 0}
            onClick={() => {
              setMenu(null);
              setMoveIds(selectedOrdered());
            }}
          >
            Sposta tracce…
          </MenuItem>
          <MenuItem
            onClick={() => {
              setMenu(null);
              setMergeIds(albumIdsOfSelection());
            }}
          >
            Unisci album…
          </MenuItem>
        </Popover>
      )}

      {menu?.kind === "columns" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 py-1" label="Colonne">
          {order.map((id) => {
            const d = defById.get(id);
            const hidden = isColumnHidden(layout, id);
            return (
              <div key={id} className="flex items-center gap-2 px-3 py-1">
                <label className="flex min-w-0 flex-1 items-center gap-2">
                  <input type="checkbox" checked={!hidden} onChange={(e) => setHidden(id, !e.target.checked)} />
                  <span className="truncate">{columnLabel(id, d?.key)}</span>
                </label>
                <Button variant="ghost" size="sm" iconOnly icon={ArrowUp} label={`Sposta ${columnLabel(id, d?.key)} a sinistra`} onClick={() => shift(id, -1)} />
                <Button variant="ghost" size="sm" iconOnly icon={ArrowDown} label={`Sposta ${columnLabel(id, d?.key)} a destra`} onClick={() => shift(id, 1)} />
              </div>
            );
          })}
          <MenuSep />
          <MenuItem onClick={() => setLayout(EMPTY_LAYOUT)}>Valori predefiniti</MenuItem>
        </Popover>
      )}

      {menu?.kind === "add" && (
        <Popover anchor={menu.anchor} onClose={() => setMenu(null)} className="w-64 p-3" label="Aggiungi colonna">
          <div className="space-y-2">
            <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">Nuova colonna tag</div>
            <input
              autoFocus
              list="col-key-options"
              className="input"
              placeholder="es. GENRE"
              aria-label="Nome del tag"
              value={newCol}
              onChange={(e) => setNewCol(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addColumn()}
            />
            <datalist id="col-key-options">
              {[...new Set([...COMMON_KEYS, ...knownKeys])].map((k) => (
                <option key={k} value={k} />
              ))}
            </datalist>
            <Button variant="primary" className="w-full" onClick={addColumn}>
              Aggiungi
            </Button>
          </div>
        </Popover>
      )}

      <BulkDialog
        spec={bulk?.spec ?? null}
        selectedIds={bulk?.selectedIds ?? []}
        visibleIds={bulk?.visibleIds ?? []}
        keys={[...new Set(["TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", ...knownKeys])]}
        actions={actions}
        onClose={() => setBulk(null)}
      />
      <MoveDialog
        open={moveIds !== null}
        trackIds={moveIds ?? []}
        actions={actions}
        onClose={() => setMoveIds(null)}
      />
      <MergeDialog open={mergeIds !== null} initialIds={mergeIds ?? []} actions={actions} onClose={() => setMergeIds(null)} />
    </div>
  );
}
