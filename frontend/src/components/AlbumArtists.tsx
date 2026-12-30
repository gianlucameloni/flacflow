import type { RuleMode } from "../api/normalization";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Check, Plus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { CreditEdit } from "../api/artistCredits";
import { api } from "../api/client";
import type { IntlArtistCredit, ReviewContext, TrackView } from "../api/types";
import { hasNonLatin } from "../grid/intl";
import { lookup } from "../grid/tags";
import { useT } from "../i18n";
import { type Layout, type Occurrence, normalizedName, compose, confirmLayout, distinctCredits, divide, occurrences, people, resolved, setVariant, joinPresets, spacedJoin, splitOn, updateCredits } from "./albumCreditDraft";
import { chipText } from "./intlShared";
import { selectedCredits, ArtistOffers, groupArtistOffers, type EditionReview } from "./normalize/ArtistOffers";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";
import { Segmented } from "./ui/Tabs";

interface Props {
  editionReview?: EditionReview;
  includeRules?: RuleMode;
  simulatedTracks?: TrackView[];
  edition?: string;
  albumId: number;
  edits: CreditEdit[];
  onChange: (edits: CreditEdit[]) => void;
  onEditingChange?: (editing: boolean) => void;
  onContext?: (context: ReviewContext) => void;
  suggestions?: IntlArtistCredit[];
  disabled?: boolean;
}

const modes = ["boundaries", "manual"] as const;
const muted = "text-xs text-zinc-600 dark:text-zinc-400";
const card = "divide-y divide-zinc-200 rounded-panel border border-zinc-200 bg-zinc-50 px-4 dark:divide-zinc-700 dark:border-zinc-700 dark:bg-zinc-800/50";

export function Names({ names }: { names: string[] }) {
  return <div className="flex flex-wrap gap-1">{names.map((name, i) =>
    <Badge key={i} tone="accent" className="max-w-full !whitespace-normal wrap-anywhere">{name}</Badge>)}</div>;
}

export function EditCredit({ group, primary, label, onConfirm, onCancel, previewVariants }: {
  group: Occurrence[];
  primary?: string;
  label: (row: Occurrence) => string;
  onConfirm: (selected: Set<string>, layout: Layout, replace: boolean, international?: string[]) => void;
  previewVariants?: (layout: Layout) => string[];
  onCancel: () => void;
}) {
  const t = useT();
  const { base: original, current, edited } = group[0]!;
  // Only the file credit has server-provided marks. Match artist_credits._SEPARATOR
  // for a proposed spelling and keep the original occurrence for saving and reset.
  const base = primary === undefined || primary === original.original ? original : {
    ...original, original: primary, confirmed: false, separators: [],
    parts: primary.split(/(\s*[,;、，；]\s*|\s+(?:feat\.?|ft\.?|featuring|with|[&＆+/×])\s+)/iu),
  };
  const [mode, setMode] = useState<typeof modes[number]>(edited || base.confirmed ? "manual" : "boundaries");
  const [separator, setSeparator] = useState<string>();
  const [join, setJoin] = useState<string>();
  const [customJoin, setCustomJoin] = useState<string>();
  const [variants, setVariants] = useState(new Map<string, string>());
  const [literal, setLiteral] = useState(false);
  const [typed, setTyped] = useState<Set<number>>(new Set());
  const [marks, setMarks] = useState(() => base.separators.length || base.confirmed ? base.separators :
    base.parts.flatMap((_, i) => i % 2 && base.parts[i - 1]?.trim() && base.parts[i + 1]?.trim() ? [i] : []));
  const [manualChanged, setManualChanged] = useState(false);
  const [manual, setManual] = useState<Layout>({ names: current.names, joins: current.joins });
  const [selected, setSelected] = useState(() => new Set(group.map((row) => row.key)));
  const [replace, setReplace] = useState(!!current.replace_plural);
  const detected = divide(base.parts, marks);
  const split = separator === undefined ? detected : splitOn(base.original, separator);
  const firstJoin = split.joins[0] ?? "";
  const mixed = split.joins.some((value) => value !== firstJoin);
  const preset = joinPresets.find((value) => value.trim() === firstJoin.trim());
  const activeJoin = join ?? (mixed ? undefined : preset ?? "custom");
  const customValue = customJoin ?? (mixed ? "" : firstJoin);
  // Keep the source spacing until the user actually chooses a format.
  const output = join === "custom" ? customValue : join;
  const layout: Layout = mode === "manual"
    ? { names: manual.names, joins: manual.joins.map((raw, i) => !literal && typed.has(i) ? spacedJoin(raw) : raw) }
    : { names: split.names, joins: split.joins.map((original) => output ?? original) };
  const keys = layout.names.map(normalizedName);
  const variantKeys = keys.map((key, i) => JSON.stringify([key, keys.slice(0, i).filter((other) => other === key).length]));
  const international = previewVariants?.(layout).map((value, i) => variants.get(variantKeys[i]!) ?? value);
  const valid = selected.size > 0 && layout.names.length <= 128 &&
    layout.names.every((name) => name.trim()) && layout.joins.every((join) => join.length) &&
    (mode === "manual" || separator === undefined || split.names.length > 1);
  const displaysWarning = base.plural.length && !replace && base.plural.join("\0") !== layout.names.join("\0");
  const editor = useRef<HTMLDivElement>(null);
  useEffect(() => {
    editor.current?.focus();
    editor.current?.scrollIntoView({ block: "nearest" });
  }, []);
  const changeManual = (next: Layout) => {
    setManualChanged(true);
    setManual(next);
  };
  const move = (from: number, to: number) => {
    const names = [...manual.names];
    [names[from], names[to]] = [names[to]!, names[from]!];
    changeManual({ ...manual, names });
  };
  return <div tabIndex={-1} ref={editor} data-testid="credit-editor" className="mt-3 space-y-4 rounded-panel border border-indigo-300 bg-white p-3 text-sm focus:outline-none dark:border-indigo-800 dark:bg-zinc-900">
    <Segmented buttons size="sm" label={t("intlReview.artistMode")} value={mode} onChange={(item) => {
      if (item === "manual" && mode !== "manual" && !manualChanged) setManual(layout);
      setMode(item);
    }} items={modes.map((value) => ({ value, label: t(`credits.${value}`), testId: `credit-${value}` }))} />
    {mode === "boundaries" && <>
      {separator === undefined && <>
        <p className={muted}>{t("credits.markHelp")}</p>
        <div className="whitespace-pre-wrap text-base">{base.parts.map((part, i) => i % 2 ?
          <Button key={i} aria-pressed={marks.includes(i)} data-testid="credit-mark" variant={marks.includes(i) ? "primary" : "secondary"}
            icon={marks.includes(i) ? Check : Plus} className="mx-1" size="sm"
            aria-label={t("intlReview.artistBoundary", { mark: part.trim(), n: (i+1)/2, credit: base.original })}
            onClick={() => setMarks(marks.includes(i) ? marks.filter((index) => index !== i) : [...marks, i])}>{part.trim()}</Button> : part)}</div>
      </>}
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2">
          <input type="checkbox" data-testid="credit-separator" checked={separator !== undefined}
            onChange={(e) => setSeparator(e.target.checked ? detected.joins[0]?.trim() ?? "" : undefined)} />
          {t("credits.splitOn")}
        </label>
        {separator !== undefined && <>
          <input className="input !w-24" aria-label={t("credits.separator")} value={separator} onChange={(e) => setSeparator(e.target.value)} />
          {joinPresets.map((s) => <Button size="sm" key={s} onClick={() => setSeparator(s.trim())}>{s.trim()}</Button>)}
          <small className="w-full wrap-anywhere">{base.original}</small>
          {split.names.length === 1 && <span className={muted}>{t("credits.noSplit")}</span>}
        </>}
      </div>
      {split.names.length > 1 && <div role="group" aria-label={t("credits.joinWith")} className="flex flex-wrap items-center gap-1">
        <span className="mr-1">{t("credits.joinWith")}</span>
        {[...joinPresets, "custom"].map((item) =>
          <Button size="sm" key={item} className="min-w-8" aria-pressed={activeJoin === item} variant={activeJoin === item ? "primary" : "secondary"}
            onClick={() => setJoin(item)}>
            {item === "custom" ? t("credits.customJoin") : item.trim()}
          </Button>)}
        {activeJoin === undefined && <span className={muted}>{t("credits.mixed")}</span>}
        {activeJoin === "custom" && <input className="input !w-28" aria-label={t("credits.customJoin")} value={customValue}
          onChange={(e) => { setJoin("custom"); setCustomJoin(e.target.value); }} />}
      </div>}
    </>}
    {mode === "manual" && <div className="space-y-2">
      {manual.joins.length > 0 && <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={literal} onChange={(e) => setLiteral(e.target.checked)} />
        {t("credits.literal")}
      </label>}
      {manual.names.map((name, i) => <div key={i} className="flex flex-wrap items-center gap-1">
        {i > 0 && <input className="input !w-24" aria-label={t("credits.join", { n: i })} data-testid="credit-join" value={manual.joins[i-1]}
          onChange={(e) => {
            setTyped(new Set(typed).add(i - 1));
            changeManual({ ...manual, joins: manual.joins.map((join, index) => index === i - 1 ? e.target.value : join) });
          }} />}
        <input aria-label={t("credits.artist", { n: i+1 })} data-testid="credit-name" className="input min-w-0 flex-1 basis-36" value={name}
          onChange={(e) => changeManual({ ...manual, names: manual.names.map((v, index) => index === i ? e.target.value : v) })} />
        <Button iconOnly icon={ArrowUp} size="sm" data-testid="credit-up" label={t("credits.up", { n: i+1 })} disabled={!i} onClick={() => move(i,i-1)} />
        <Button iconOnly icon={ArrowDown} size="sm" label={t("credits.down", { n: i+1 })} disabled={i === manual.names.length-1} onClick={() => move(i,i+1)} />
        <Button iconOnly icon={X} size="sm" label={t("credits.delete", { n: i+1 })} disabled={manual.names.length === 1}
          onClick={() => {
            const removed = Math.max(0, i - 1);
            setTyped(new Set([...typed].filter((j) => j !== removed).map((j) => j > removed ? j - 1 : j)));
            changeManual({ names: manual.names.filter((_, index) => index !== i), joins: manual.joins.filter((_, index) => index !== removed) });
          }} />
      </div>)}
      <Button icon={Plus} size="sm" onClick={() => changeManual({ names: [...manual.names, ""], joins: [...manual.joins, ", "] })}>{t("credits.add")}</Button>
    </div>}
    <div aria-live="polite" className="space-y-1">
      <span className={muted}>{t("credits.preview")}</span>
      <Names names={layout.names} />
      <p className="whitespace-pre-wrap" data-testid="credit-composition">{compose(layout)}</p>
    </div>
    {international && layout.names.length > 1 && <div className="space-y-2">
      <span className={muted}>{t("credits.intlPreview")}</span>
      <p className="whitespace-pre-wrap wrap-anywhere" data-testid="credit-intl-preview">{compose(layout, international)}</p>
      {layout.names.map((name, i) => {
        if (!hasNonLatin(name)) return null;
        const key = variantKeys[i]!;
        const value = international[i] ?? "";
        const keep = value === name;
        const update = (text: string) => setVariants(new Map(variants).set(key, text));
        return <div key={key} className="flex flex-wrap items-center gap-2">
          <label className="flex flex-1 flex-wrap items-center gap-2">
            {name}
            <input className="input min-w-0 flex-1 basis-44" data-testid="credit-inline-variant"
              placeholder={t("credits.missing")} value={value} onChange={(e) => update(e.target.value)} />
          </label>
          {!value.trim() && <Badge tone="warn">{t("credits.missing")}</Badge>}
          <Button size="sm" aria-pressed={keep} variant={keep ? "primary" : "secondary"}
            onClick={() => update(keep ? "" : name)}>{t("credits.fallback")}</Button>
        </div>;
      })}
    </div>}
    <details>
      <summary className="cursor-pointer">{t("artistCredits.affectedTracks")} · {selected.size}/{group.length}</summary>
      <div className="max-h-44 overflow-y-auto">{group.map((row) => <label key={row.key} className="flex items-start gap-2 py-1">
        <input type="checkbox" checked={selected.has(row.key)} data-testid="credit-scope" onChange={() => {
          const next = new Set(selected);
          if (next.has(row.key)) next.delete(row.key); else next.add(row.key);
          setSelected(next);
        }} />{label(row)}
      </label>)}</div>
    </details>
    {!!displaysWarning && <Alert tone="warn">{t("credits.pluralConflict")}</Alert>}
    {base.plural.length > 0 && <label className="flex items-start gap-2">
      <input type="checkbox" checked={replace} onChange={(event) => setReplace(event.target.checked)} />
      {t("credits.replacePlural")} · {base.plural.join(" / ")}
    </label>}
    <div className="flex flex-wrap gap-2">
      <Button variant="ghost" className="mr-auto" onClick={onCancel} data-testid="credit-cancel">{t("common.cancel")}</Button>
      <Button data-testid="credit-one" disabled={!selected.size} onClick={() => onConfirm(selected, { names:[base.original], joins:[] }, replace)}>{t("credits.one")}</Button>
      <Button variant="primary" data-testid="credit-confirm" disabled={!valid} onClick={() => onConfirm(selected, { ...layout, names: layout.names.map((name) => name.trim()) }, replace, international)}>{t("credits.confirm")}</Button>
    </div>
  </div>;
}

export function artistVariants(rows: Occurrence[], suggestions?: IntlArtistCredit[]) {
  const identities = people(rows);
  const available = (row: Occurrence, name: string) => suggestions?.flatMap((credit) =>
    !credit.ambiguous && row.base.tag === credit.tag && row.base.original === credit.original && credit.track_ids.includes(row.track)
      ? credit.suggestions?.[name] ?? [] : []) ?? [];
  const allVariants = identities.map((person) => {
    const candidates = person.ambiguous ? [] : person.positions.flatMap(({ row }) => available(row, person.name));
    const choices = [...new Map(candidates.filter((c) => c.value !== person.name).map((c) => [c.value, c])).values()];
    const source = candidates.find((candidate) => candidate.proposal_id && person.positions.some(({ row, index }) => row.current.variant_sources?.[index] === candidate.proposal_id));
    return { person, choices, source };
  });
  return { allVariants, available };
}

// Only change catalog-backed positions. Manual variants, splits and unrelated tracks stay intact.
export function editionVariants(
  rows: Occurrence[], variants: ReturnType<typeof artistVariants>, edition: string,
  action: "defaults" | "select" | "deselect", removed?: Record<number, string[]>,
) {
  const changes = new Map<string, CreditEdit | null>();
  for (const { person, choices } of variants.allVariants) {
    if (person.ambiguous) continue;
    const offers = choices.filter(c => c.release === edition && c.value.trim());
    for (const { row, index } of person.positions) {
      const current = changes.get(row.key) ?? row.current;
      const previous = current.variant_sources?.[index];
      const international = current.names.map((_, i) => current.international[i] ?? "");
      const variant_sources = current.names.map((_, i) => current.variant_sources?.[i] ?? null);
      if (action === "deselect") {
        if (!previous) continue;
        international[index] = row.base.international[row.base.names.indexOf(person.name)] ?? "";
        variant_sources[index] = null;
      } else {
        if (previous || international[index] || offers.length !== 1 || (person.value && person.value !== offers[0]!.value)) continue;
        const candidate = variants.available(row, person.name).find(c =>
          c.release === edition && c.value === offers[0]!.value && c.proposal_id);
        if (!candidate?.proposal_id) continue;
        if (action === "defaults" && (candidate.style_only || !hasNonLatin(person.name) || candidate.note || removed?.[row.track]?.includes(row.base.tag + "_INTL"))) continue;
        international[index] = candidate.value;
        variant_sources[index] = candidate.proposal_id;
      }
      const restored = action === "deselect" && !variant_sources.some(Boolean) && !current.replace_plural &&
        row.base.parts.length === 1 && current.names.length === 1 && current.names[0] === row.base.names[0] &&
        international[0] === (row.base.international[0] ?? "");
      changes.set(row.key, restored ? null : { ...current, international, variant_sources });
    }
  }
  return changes.size ? updateCredits(rows, changes) : undefined;
}

export function useAlbumCredits(albumId: number, includeRules: RuleMode = false, enabled = true) {
  return useQuery({
    queryKey: ["album-credits", albumId, includeRules],
    queryFn: ({ signal }) => api.albumCredits(albumId, includeRules, signal),
    enabled: query => enabled && query.state.status !== "error", gcTime: 0, staleTime: Infinity, retry: false,
  });
}

export function AlbumArtists({ editionReview, albumId, includeRules, simulatedTracks, edition, edits, onChange, onContext, onEditingChange, suggestions, disabled }: Props) {
  const t = useT();
  const query = useAlbumCredits(albumId, includeRules);
  const tracks = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), staleTime: Infinity });
  const [open, setOpen] = useState<string>();
  const [aliases, setAliases] = useState(false);
  const contextCallback = useRef(onContext);
  contextCallback.current = onContext;
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (query.data) contextCallback.current?.({ review_revision: query.data.review_revision, saved_release: query.data.saved_release });
  }, [query.data]);
  const editing = (key?: string) => {
    setOpen(key);
    onEditingChange?.(key !== undefined);
    if (!key) requestAnimationFrame(() => opener.current?.focus());
  };
  if (query.error) return <Alert tone="error">{query.error.message}</Alert>;
  if (!query.data) return <Spinner />;
  const trackNames = new Map((simulatedTracks ?? tracks.data?.tracks)?.map((track) => [track.id, [track.disc, lookup(track.tags, "TRACKNUMBER")?.[0], lookup(track.tags, "TITLE")?.[0] || track.filename].filter(Boolean).join(" · ")]));
  const label = (row: Occurrence) => row.base.tag + " · " + (trackNames.get(row.track) ?? row.track);
  const fills = editionReview ? selectedCredits(editionReview.offers, editionReview.choices) : [];
  const rows = occurrences([...query.data.credits, ...fills], edits);
  const groups = distinctCredits(rows);
  const offers = editionReview && groupArtistOffers(editionReview, groups);
  const review = artistVariants(rows, suggestions);
  const { allVariants, available } = review;
  const select = edition && editionVariants(rows, review, edition, "select");
  const deselect = edition && editionVariants(rows, review, edition, "deselect");
  const editions = new Map<string, Set<string>>();
  for (const offer of editionReview?.offers ?? []) {
    if (!offer.current || offer.current === offer.value) continue;
    for (const id of offer.ids) {
      const key = JSON.stringify([offer.tag, id, offer.current]);
      if (!editions.has(key)) editions.set(key, new Set());
      editions.get(key)!.add(offer.value);
    }
  }
  const variants = allVariants.filter(({person, choices}) => aliases || choices.length || person.value && person.value !== person.name || hasNonLatin(person.name));
  // Keep shared credits editable once across both roles.
  const sections = editionReview ? (["ALBUMARTIST", "both", "ARTIST"] as const).map(role => ({
    role,
    credits: groups.filter(group => group.every(row => row.base.tag === group[0]!.base.tag)
      ? group[0]!.base.tag === role : role === "both"),
    extra: new Map([...offers?.get("") ?? []].filter(([, items]) => items[0]!.tag === role)),
  })) : [{ role: "both" as const, credits: groups, extra: undefined }];
  return <fieldset disabled={disabled} data-testid="album-artists" className="mx-auto min-w-0 max-w-5xl space-y-4 wrap-anywhere">
    <div>
      <h3 className="text-xl font-semibold">{t("credits.title")}</h3>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">{t("credits.help")}</p>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="font-semibold">{t("credits.distinct")}</h4><Badge tone="accent">{t("credits.scope")}</Badge></div>
    {editionReview && <p className={muted}>{t("norm.artistTags")}</p>}
    {!groups.length && !offers?.size && <p>{t("credits.empty")}</p>}
    {sections.map(({ role, credits, extra }) => (credits.length || extra?.size) ? <section key={role} className={card}>
      {editionReview && <h5 className="py-3 font-semibold">{t(role === "both" ? "norm.sharedArtists"
        : role === "ALBUMARTIST" ? "norm.albumArtists" : "norm.trackArtists")}</h5>}
      {editionReview && !open && !!extra?.size && <ArtistOffers review={editionReview} groups={extra} trackNames={trackNames} />}
      {credits.map((group) => {
        const first = group[0]!;
        const { key, current, base, edited } = first;
        const pending = !resolved(first);
        const tags = [...new Set(group.map((row) => row.base.tag))];
        return <div className="space-y-2 py-4" key={key} data-testid="album-credit" data-original={base.original}>
          <div className="flex flex-wrap items-center gap-2">
            <div className="min-w-0 flex-1 basis-48">
              <strong>{compose(current)}</strong>
              {(base.source_text || base.original) !== compose(current) && <p className={muted}>{t("credits.before")} · {base.source_text || base.original}</p>}
              <p className={muted}>{tags.join(" · ")} · {t("count.track", { n: new Set(group.map((row) => row.track)).size })}</p>
            </div>
            <Badge tone={pending ? "warn" : "ok"}>{t(pending ? "credits.pending" : editionReview ? "norm.namesConfirmed" : "credits.resolved")}</Badge>
            {edited && <Button size="sm" variant="ghost" disabled={!!open} onClick={() => onChange(updateCredits(rows, new Map(group.map((row) => [row.key, null]))))}>{t("credits.reset")}</Button>}
            <Button size="sm" data-testid="credit-edit" disabled={!!open} onClick={(event) => { opener.current = event.currentTarget; editing(key); }}>
              {t(pending ? "credits.review" : "credits.edit")}
            </Button>
          </div>
          {editionReview && !open && <ArtistOffers review={editionReview} groups={offers?.get(key)} trackNames={trackNames} />}
          {base.plural.length > 0 && (base.plural_conflict || edited && current.names.join("\0") !== base.plural.join("\0")) && !current.replace_plural && <Alert tone="warn">{t("credits.pluralConflict")} · {base.plural.join(" / ")}</Alert>}
          {base.whole_alternate && <p className={muted}>{t("credits.before")} · {base.whole_alternate}</p>}
          {base.ambiguous && <Alert tone="warn">{t("metadata.loss.ambiguous_credit")}</Alert>}
          {open === key ? <EditCredit group={group} label={label} onCancel={() => editing()} onConfirm={(selected, layout, replace) => {
            onChange(confirmLayout(rows, selected, layout, replace));
            editing();
          }} /> : !pending && current.names.length > 1 && <Names names={current.names} />}
        </div>;
      })}
    </section> : null)}
    {!!allVariants.length && <div className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="font-semibold">{t("credits.variants")}</h4>
      {(select || deselect) && <div className="flex gap-2">
        <Button size="sm" data-testid="norm-select-all" disabled={!!open || !select}
          onClick={() => select && onChange(select)}>{t("norm.selectAll")}</Button>
        <Button size="sm" data-testid="norm-deselect-all" disabled={!!open || !deselect}
          onClick={() => deselect && onChange(deselect)}>{t("norm.deselectAll")}</Button>
      </div>}
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={aliases} onChange={() => setAliases(!aliases)} />{t("credits.aliases")}</label>
    </div>}
    {variants.length > 0 && <>
      <div className={card}>
        {variants.map(({ person, choices, source }) => {
          // A whole collaboration is never a translation of one of its members.
          const single = person.ambiguous ? [] : person.positions.flatMap(({ row }) =>
            row.current.names.length === 1 && row.base.original === person.name
              ? [...(editions.get(JSON.stringify([row.base.tag, row.track, person.name])) ?? [])] : []
          ).filter(value => !choices.some(c => c.value === value));
          const updated = person.positions.some(({ row, index }) => row.edited && (row.base.international[row.base.names.indexOf(row.current.names[index]!)] ?? "") !== person.value);
          return <div key={person.key} className="grid items-center gap-2 py-3 text-sm sm:grid-cols-[1fr_2fr_1fr]">
            <div>{person.name}{person.ambiguous && <small className="block">{label(person.positions[0]!.row)}</small>}</div>
            <div className="space-y-1">
              <input aria-label={t("intlReview.resultFor", { name: person.name })} data-testid="credit-variant" disabled={!!open} className="input w-full" value={person.value}
                placeholder={t("credits.fallback")} onChange={(event) => onChange(setVariant(rows, person, event.target.value))} />
              {person.value && person.positions.some(({ row, index }) => !row.current.international[index]) &&
                <button type="button" disabled={!!open} className="link text-xs" onClick={() => onChange(setVariant(rows, person, person.value))}>{t("credits.reuse")}</button>}
              {[...new Set(single)].map(value =>
                <button key={value} type="button" className="link text-xs" disabled={!!open}
                  onClick={() => onChange(setVariant(rows, person, value))}>{t("norm.asIntl")} · {value}</button>)}
              {choices.map((candidate) => <button key={candidate.value} type="button" className="link text-xs" disabled={!!open}
                onClick={() => onChange(setVariant(rows, person, candidate.value, (row) =>
                  available(row, person.name).find((item) => item.value === candidate.value && item.source === candidate.source)?.proposal_id))}>{candidate.value} · {chipText(candidate)}{candidate.confidence === "low" && ` · ${t("intlReview.low")}`}</button>)}
            </div>
            <span className={muted}>{source ? chipText(source) : t(updated ? "credits.changed" : person.value ? "credits.local" : "credits.fallback")}</span>
          </div>;
        })}
      </div>
      <h4 className="font-semibold">{t("credits.previewIntl")}</h4>
      <div className={card} data-testid="credit-composed">
        {groups.map(([row]) => row && <div key={row.key} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
          <span>{compose(row.current)}</span><strong>{resolved(row) ? compose(row.current, row.current.international) : t("credits.pending")}</strong>
        </div>)}
      </div>
    </>}
  </fieldset>;
}
