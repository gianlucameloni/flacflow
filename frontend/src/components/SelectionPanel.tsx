import { SettingsLink } from "./SettingsLink";
import { AlertTriangle, AudioLines, ChevronDown, Languages, List, Pause, Play, Plus, Trash2 } from "lucide-react";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { TrackRow } from "../api/types";
import type { TrackActions } from "../hooks/useTrackActions";
import { toastUndoable } from "../hooks/useHistory";
import {
  COMMON_KEYS,
  REQUIRED_TAGS,
  FIXED_TAGS,
  findKey,
  isMultilineTag,
  isRequiredTag,
  formatBytes,
  formatValues,
  isValidKey,
  lookup,
  needsListEditor,
  parseValues,
} from "../grid/tags";
import { type IntlBase, INTL_BASES, intlValues, needsIntl } from "../grid/intl";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useReview } from "./FindingAction";
import { formatDuration, formatKhz } from "../lib";
import { AnalysisCell } from "./AnalysisBadge";
import { GenreSuggestions } from "./GenreSuggestions";
import { CoverPanel } from "./CoverPanel";
import { usePlayer } from "./Player";
import { MultiValueEditor } from "./MultiValueEditor";
import { type Anchor, MenuItem, Popover, anchorOf } from "./Popover";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { useT } from "../i18n";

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

function makeField(selected: TrackRow[], key: string): Field {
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
}

/** The spelling a tag has on these tracks (case-insensitive), else the one given. */
function spellingOf(selected: TrackRow[], key: string): string {
  for (const t of selected) for (const k of Object.keys(t.tags)) if (k.toUpperCase() === key.toUpperCase()) return k;
  return key;
}

/** Every tag of the selection, the fixed and required ones always (an absent one is an empty field to fill). */
function buildFields(selected: TrackRow[]): Field[] {
  const spelling = new Map<string, string>();
  for (const t of selected) for (const k of Object.keys(t.tags)) if (!spelling.has(k.toUpperCase())) spelling.set(k.toUpperCase(), k);
  // Show required tag fields even when their values are empty.
  for (const k of [...FIXED_TAGS, ...REQUIRED_TAGS]) if (!spelling.has(k)) spelling.set(k, k);
  const folded = [...spelling.keys()];
  const rank = (f: string) => {
    const i = FIELD_ORDER.indexOf(f);
    return i >= 0 ? i : FIELD_ORDER.length;
  };
  folded.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  return folded.map((f) => makeField(selected, spelling.get(f) as string));
}

/** The configured album-level fields (Settings › General), in the configured order. */
function buildAlbumFields(selected: TrackRow[], keys: string[]): Field[] {
  return keys.map((k) => makeField(selected, spellingOf(selected, k)));
}

/** What a new install shows (backend core/general.py DEFAULT_ALBUM_FIELDS) until the settings are loaded. */
export const DEFAULT_ALBUM_FIELDS = ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"];

function FieldRow({
  field,
  selected,
  actions,
  focusId,
  intl,
  finding,
}: {
  /** an open finding tied to this field («missing tag»): shown inline, the field is highlighted */
  finding?: boolean;
  /** the international title of this field (DESIGN 18.10): a chip when it can be looked up, the stored value otherwise */
  intl?: { albumId: number; chip: boolean; values: string[] };
  field: Field;
  selected: TrackRow[];
  actions: TrackActions;
  /** changes whenever this field must take the focus */
  focusId?: number;
}) {
  const t = useT();
  const inputRef = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focusId === undefined) return;
    inputRef.current?.focus();
    inputRef.current?.scrollIntoView({ block: "nearest" });
  }, [focusId]);
  const empty = field.counts.size === 1 && field.counts.has("");
  const missingN = field.counts.get("") ?? 0;
  const flagged = !!finding && missingN > 0;
  const mixed = field.counts.size > 1;
  const multiline = isMultilineTag(field.key);
  const current = mixed ? "" : multiline ? (field.uniform ?? []).join("\n") : [...field.counts.keys()][0] ?? "";
  const [draft, setDraft] = useState<{ text: string; initial: TrackRow[] } | null>(null);
  const cancelBlur = useRef(false);
  const change = (text: string) => setDraft(prev => ({ text, initial: prev?.initial ?? selected }));
  const keyDown = (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      cancelBlur.current = true;
      e.currentTarget.blur();
    } else if (e.key === "Enter" && (!multiline || e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      e.currentTarget.blur();
    }
  };
  const [menu, setMenu] = useState<Anchor | null>(null);
  const [list, setList] = useState<Anchor | null>(null);
  const complex = multiline ? field.uniform !== null && field.uniform.length > 1 : field.uniform !== null && needsListEditor(field.uniform);
  const ids = selected.map((t) => t.id);
  const qc = useQueryClient();
  const review = useReview(intl?.albumId ?? selected[0]?.album_id ?? 0);

  const setAll = (values: string[], initial = selected) =>
    void actions
      .edit(
        initial.map(track => ({
          track_id: track.id,
          expected_tags: { [field.key]: lookup(track.tags, field.key) ?? [] },
          ops: [values.length ? { op: "set" as const, key: field.key, values } : { op: "remove" as const, key: field.key }],
        })),
        values.length ? { code: "label.op_set", params: { key: field.key } } : { code: "label.op_remove", params: { key: field.key } },
      )
      .then((result) => {
        if (result && values.length === 0) toastUndoable(qc, result, t("workspace.keyRemovedFromTracks", { key: field.key, n: ids.length }));
      });

  const commit = () => {
    const cancelled = cancelBlur.current;
    cancelBlur.current = false;
    setDraft(null);
    if (cancelled || !draft || complex) return;
    const { text, initial } = draft;
    if (!mixed && text === current) return;
    setAll(multiline ? (text.trim() ? [text.trim()] : []) : parseValues(text), initial);
  };

  return (
    <div className="space-y-0.5" data-testid={`field-${field.key.toUpperCase()}`} data-empty={empty ? "1" : undefined}>
      <div className="flex items-center justify-between text-xs font-medium text-zinc-700 dark:text-zinc-300">
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="font-mono">{field.key}</span>
          {flagged && (
            <span className="inline-flex items-center gap-1 font-normal text-amber-700 dark:text-amber-400" data-testid="field-finding">
              <AlertTriangle size={12} aria-hidden /> {t("panel.missingOn", { n: missingN })}
            </span>
          )}
        </span>
        <span className="flex gap-0.5">
          {field.uniform !== null && !multiline && (
            <Button
              variant="ghost"
              size="sm"
              iconOnly
              icon={List}
              label={t("workspace.multipleValues")}
              title={t("workspace.multiTitle", { key: field.key })}
              aria-label={t("workspace.multiValuesOf", { key: field.key })}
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
            label={t("workspace.removeTagKey", { key: field.key })}
            title={t("workspace.removeKeyFromSelected", { key: field.key })}
            onClick={() => setAll([])}
          />
        </span>
      </div>
      {intl?.chip && (
        <button type="button" className="badge badge-info cursor-pointer gap-1 hover:underline" data-testid="intl-chip-side" onClick={() => review("intl_titles")}>
          <Languages size={12} aria-hidden /> {t("intlReview.chipAvailable")}
        </button>
      )}
      <div className="flex gap-1">
        {multiline ? (
          <textarea
            ref={inputRef}
            rows={4}
            spellCheck={false}
            className="input min-w-0 flex-1 resize-y font-mono text-xs"
            value={draft?.text ?? current}
            readOnly={complex}
            title={complex ? t("workspace.valueContainingUse") : undefined}
            placeholder={mixed ? t("workspace.differentValues") : ""}
            aria-label={field.key}
            data-testid={`textarea-${field.key.toUpperCase()}`}
            onChange={(e) => change(e.target.value)}
            onBlur={commit}
            onKeyDown={keyDown}
          />
        ) : (
        <input
          ref={inputRef}
          className={`input min-w-0 flex-1 ${(empty && isRequiredTag(field.key)) || flagged ? "!border-amber-400 !bg-amber-50 dark:!border-amber-700 dark:!bg-amber-950/30" : ""}`}
          value={draft?.text ?? current}
          readOnly={complex}
          title={complex ? t("workspace.valueContainingUse") : undefined}
          placeholder={mixed ? t("workspace.differentValues") : empty && isRequiredTag(field.key) ? t("status.requiredPlaceholder") : ""}
          aria-label={field.key}
          onChange={(e) => change(e.target.value)}
          onBlur={commit}
          onKeyDown={keyDown}
        />
        )}
        {mixed && !multiline && (
          <Button
            size="sm"
            iconOnly
            icon={ChevronDown}
            label={t("workspace.distinctValues", { key: field.key })}
            aria-haspopup="menu"
            onClick={(e) => setMenu(anchorOf(e.currentTarget))}
          />
        )}
      </div>
      {field.key.toUpperCase() === "GENRE" && !draft && <GenreSuggestions selected={selected} actions={actions} />}
      {intl && intl.values.length > 0 && (
        <div className="flex items-center gap-2 text-xs text-zinc-600 dark:text-zinc-300" data-testid="intl-stored">
          <span className="min-w-0 truncate">{t("intlReview.sideValue", { value: intl.values.join(" / ") })}</span>
          <button type="button" className="link shrink-0" data-testid="intl-edit" onClick={() => review("intl_titles")}>
            {t("intlReview.sideEdit")}
          </button>
        </div>
      )}
      {menu && (
        <Popover anchor={menu} onClose={() => setMenu(null)} className="min-w-48 max-w-80 py-1" label={t("workspace.valuesOf", { name: field.key })}>
          {[...field.counts].map(([v, n]) => (
            <MenuItem
              key={v}
              hint={`×${n}`}
              onClick={() => {
                setMenu(null);
                setAll(parseValues(v));
              }}
            >
              {v === "" ? <i className="text-zinc-500 dark:text-zinc-400">{t("workspace.empty")}</i> : v}
            </MenuItem>
          ))}
        </Popover>
      )}
      {list && field.uniform && (
        <MultiValueEditor
          anchor={list}
          initial={field.uniform}
          title={t("workspace.valuesOf", { name: field.key })}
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

function PlayButton({ trackId, onPlay }: { trackId: number; onPlay: (id: number) => void }) {
  const t = useT();
  const p = usePlayer();
  const active = p.current?.id === trackId && p.playing;
  return (
    <Button icon={active ? Pause : Play} data-testid="panel-play" onClick={() => onPlay(trackId)}>
      {active ? t("player.pause") : t("player.play")}
    </Button>
  );
}

function StreamInfo({ selected }: { selected: TrackRow[] }) {
  const tr = useT();
  const formats = new Map<string, number>();
  let dur = 0;
  let size = 0;
  for (const t of selected) {
    const khz = (t.sample_rate / 1000).toFixed(t.sample_rate % 1000 ? 1 : 0);
    const ch = t.channels === 2 ? tr("common.stereo") : `${t.channels} ch`;
    // a lossy source has no bit depth: its codec and bitrate say what it is (DESIGN 18.15)
    const f = t.lossy ? [t.format_label, formatKhz(t.sample_rate), ch].join(" · ") : `FLAC ${khz} kHz / ${t.bit_depth} bit · ${ch}`;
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
        {selected.length > 1 ? ` ${tr("workspace.totalWord")}` : ""} · {formatBytes(size)}
      </div>
      {selected.length === 1 && (
        <div className="break-all font-mono text-xs text-zinc-500 dark:text-zinc-400" title={selected[0]?.rel_path}>
          {selected[0]?.filename}
        </div>
      )}
    </div>
  );
}

/**
 * Side panel (DESIGN 18.12). With tracks selected: «Track fields», the shared album fields (expanded), add tag,
 * stream, covers. On the album page with nothing selected: the album-level fields (Settings › General) written to
 * every track of the album, the cover, add tag and a hint. Elsewhere with nothing selected: a hint.
 */
export function SelectionPanel({
  tracks,
  selection,
  actions,
  knownKeys,
  onSpectrogram,
  onPlay,
  focusRequest,
  albumView,
}: {
  focusRequest?: { tag: string; id: number } | null;
  tracks: TrackRow[];
  selection: ReadonlySet<number>;
  actions: TrackActions;
  knownKeys: string[];
  onSpectrogram?: (trackId: number) => void;
  onPlay?: (trackId: number) => void;
  /** the tracks are one album: with nothing selected the panel edits the album as a whole */
  albumView?: boolean;
}) {
  const t = useT();
  const selected = useMemo(() => tracks.filter((t) => selection.has(t.id)), [tracks, selection]);
  const albumMode = !!albumView && selected.length === 0 && tracks.length > 0;
  const albumReview = useReview(tracks[0]?.album_id ?? 0);
  const target = albumMode ? tracks : selected; // the tracks the fields read and write
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, enabled: wsLoaded });
  const general = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings, enabled: wsLoaded && !!albumView });
  const albumKeys = useMemo(() => (albumView ? (general.data?.album_fields ?? DEFAULT_ALBUM_FIELDS) : []), [albumView, general.data]);
  const albumKeySet = useMemo(() => new Set(albumKeys.map((k) => k.toUpperCase())), [albumKeys]);
  const albumFields = useMemo(() => buildAlbumFields(target, albumKeys), [target, albumKeys]);
  const trackFields = useMemo(() => buildFields(selected).filter((f) => !albumKeySet.has(f.key.toUpperCase())), [selected, albumKeySet]);
  // the shared album fields start expanded (a user who closes the group keeps it closed while the panel stays mounted)
  const [sharedOpen, setSharedOpen] = useState(true);
  const wanted = focusRequest?.tag.toUpperCase();
  useEffect(() => {
    if (wanted && albumKeySet.has(wanted)) setSharedOpen(true);
  }, [focusRequest?.id, wanted, albumKeySet]);

  if (target.length === 0) {
    return (
      <div className="card p-4 text-sm text-zinc-500 dark:text-zinc-400" data-testid="side-panel">
        {t("workspace.selectOneOr")}
      </div>
    );
  }
  // international titles (DESIGN 18.10): the first selected album with the open note decides where the chip leads
  const intlAlbum = (albums.data ?? []).find((a) => target.some((s) => s.album_id === a.id) && a.findings.some((f) => f.key === "intl_titles" && !f.dismissed));
  const intlFor = (key: string) => {
    const base = INTL_BASES.find((b) => b === key.toUpperCase()) as IntlBase | undefined;
    if (!base) return undefined;
    const mine = intlAlbum ? target.filter((s) => s.album_id === intlAlbum.id) : [];
    return { albumId: intlAlbum?.id ?? (target[0] as TrackRow).album_id, chip: !!intlAlbum && needsIntl(mine, base), values: intlValues(target, base) };
  };
  // an open «missing tag» finding of the album(s) on screen is shown on its field
  const openMissing = new Set(
    (albums.data ?? [])
      .filter((a) => target.some((s) => s.album_id === a.id))
      .flatMap((a) => a.findings.filter((f) => f.key.startsWith("tag_missing:") && !f.dismissed).map((f) => f.key.slice("tag_missing:".length))),
  );
  const ids = target.map((t) => t.id);
  // Reset drafts only when the target tracks change, not when a sibling tag refreshes.
  const selectionKey = ids.join(",");
  const options = [...new Set([...COMMON_KEYS, ...knownKeys])];
  const row = (f: Field) => (
    <FieldRow
      key={f.key}
      field={f}
      selected={target}
      actions={actions}
      intl={intlFor(f.key)}
      finding={openMissing.has(f.key.toUpperCase())}
      focusId={focusRequest && focusRequest.tag.toUpperCase() === f.key.toUpperCase() ? focusRequest.id : undefined}
    />
  );

  const addTag = () => {
    const key = newKey.trim();
    if (!key) return;
    if (!isValidKey(key)) {
      toast(t("workspace.invalidTagName"), "error");
      return;
    }
    const values = parseValues(newValue);
    if (values.length === 0) {
      toast(t("workspace.enterAValue"), "error");
      return;
    }
    const exists = target.some((t) => findKey(t.tags, key) !== undefined);
    void actions
      .edit(ids.map((id) => ({ track_id: id, ops: [{ op: "set" as const, key, values }] })), { code: "label.op_set", params: { key } })
      .then((ok) => {
        if (ok) {
          setNewKey("");
          setNewValue("");
          if (!exists) toast(t("workspace.tagAddedToTracks", { key, n: ids.length }));
        }
      });
  };

  const addTagBlock = (
    <div className="space-y-1 border-t border-zinc-200 pt-3 dark:border-zinc-700">
      <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("common.addTag")}</div>
      <div className="flex gap-1">
        <input
          list="side-tag-options"
          className="input w-2/5 min-w-0"
          placeholder="TAG"
          aria-label={t("workspace.newTag")}
          value={newKey}
          onChange={(e) => setNewKey(e.target.value)}
        />
        <input
          className="input min-w-0 flex-1"
          placeholder={t("workspace.valuePlaceholder")}
          aria-label={t("workspace.newTagValue")}
          value={newValue}
          onChange={(e) => setNewValue(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && addTag()}
        />
        <Button iconOnly icon={Plus} label={t("common.addTag")} onClick={addTag} />
      </div>
      <datalist id="side-tag-options">
        {options.map((k) => (
          <option key={k} value={k} />
        ))}
      </datalist>
    </div>
  );

  if (albumMode) {
    return (
      <div className="card space-y-4 p-4" data-testid="side-panel" data-mode="album">
        <div className="text-sm font-medium" data-testid="panel-title">
          {t("panel.albumTitle", { n: tracks.length })}
        </div>
        <button type="button" className="link text-sm" data-testid="panel-artists" onClick={() => albumReview("artists")}>{t("credits.menu")}</button>
        <div className="space-y-3" key={selectionKey} data-testid="album-fields">
          {albumFields.map(row)}
        </div>
        <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
          <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("workspace.covers")}</div>
          <CoverPanel selected={tracks} actions={actions} albumTracks={tracks} />
        </div>
        {addTagBlock}
        <p className="border-t border-zinc-200 pt-3 text-xs text-zinc-500 dark:border-zinc-700 dark:text-zinc-400" data-testid="panel-footer">
          {t("panel.selectTracksHint")}{" "}
          <SettingsLink search={{ tab: "albums", section: "tags" }} data-testid="customize-fields">
            {t("panel.customizeFields")}
          </SettingsLink>
        </p>
      </div>
    );
  }

  return (
    <div className="card space-y-4 p-4" data-testid="side-panel">
      <div className="text-sm font-medium">{t("workspace.tracksSelectedN", { n: selected.length })}</div>
      {albumView && <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("panel.trackFields")}</div>}
      <div className="space-y-3" key={selectionKey}>
        {trackFields.map(row)}
      </div>
      {albumView && albumFields.length > 0 && (
        <details className="space-y-3 border-t border-zinc-200 pt-3 dark:border-zinc-700" open={sharedOpen} onToggle={(e) => setSharedOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid="shared-fields">
          <summary className="cursor-pointer text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("panel.albumFieldsShared", { n: albumFields.length })}</summary>
          <div className="space-y-3 pt-2" key={selectionKey}>
            {albumFields.map(row)}
          </div>
        </details>
      )}
      {addTagBlock}
      <div className="space-y-1 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("workspace.stream")}</div>
        <StreamInfo selected={selected} />
        {selected.length === 1 && onSpectrogram && (
          <>
            <AnalysisSummary track={selected[0] as TrackRow} />
            <div className="mt-1 flex flex-wrap gap-2">
              {onPlay && <PlayButton trackId={(selected[0] as TrackRow).id} onPlay={onPlay} />}
              <Button icon={AudioLines} data-testid="open-spectrogram" onClick={() => onSpectrogram((selected[0] as TrackRow).id)}>
                {t("workspace.spectrogram")}
              </Button>
            </div>
          </>
        )}
      </div>
      <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        <div className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("workspace.covers")}</div>
        <CoverPanel selected={selected} actions={actions} albumTracks={albumView ? tracks : undefined} />
      </div>
    </div>
  );
}
