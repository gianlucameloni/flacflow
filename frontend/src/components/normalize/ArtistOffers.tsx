import type { AlbumCredit, CreditEdit } from "../../api/artistCredits";
import { useT } from "../../i18n";
import type { AlbumContext } from "../../api/normalization";
import type { IntlEdit } from "../../api/types";
import { lookup } from "../../grid/tags";
import { occurrence, occurrences, people, type Occurrence } from "../albumCreditDraft";
import { MatchReasons, SOURCE_NAME } from "../intlShared";
import { unreviewedField, selection, type Choices, type Proposal } from "./decisions";

export interface EditionReview {
  offers: Proposal[];
  paired: IntlEdit[];
  overridden: Set<string>;
  choices: Choices;
  change: (next: Choices) => void;
}

export function selectedCredits(offers: Proposal[], choices: Choices) {
  return offers.flatMap(p => !p.replace && p.online?.credits && selection(p, choices).checked
    ? p.online.credits : []);
}

// A release may credit a solo artist only at album level. Keep the provider's
// original offer intact and derive the other role from the current selection.
export function pairSoloCredits(
  ctx: AlbumContext, bases: AlbumCredit[], edits: CreditEdit[], proposals: Proposal[], choices: Choices,
): IntlEdit[] {
  const enabled = new Set([...ctx.schema.required, ...ctx.schema.recommended]);
  if (!enabled.has("ARTIST") || !enabled.has("ALBUMARTIST")) return [];
  const offered = new Set<string>();
  const variants = new Map<string, string>();
  const blocked = new Set<string>();
  for (const p of proposals) {
    if (p.scope !== "artist") continue;
    const pick = selection(p, choices);
    for (const id of p.ids) {
      const key = (p.intl?.tag ?? p.tag) + id;
      offered.add(key);
      if (pick.manual || (!p.intl && pick.checked) || p.online?.name_class === "warning") blocked.add(key);
      if (p.intl && pick.checked && pick.value.trim()) variants.set(key, pick.value.trim());
    }
  }
  const result: IntlEdit[] = [];
  for (const person of people(occurrences(bases, edits))) {
    if (person.ambiguous) continue;
    const solo = new Map<string, Occurrence>();
    const spellings = new Set<string>();
    for (const { row } of person.positions) {
      const { base, track } = row;
      const key = base.tag + track;
      const tags = ctx.tags[track] ?? {};
      if (row.edited || blocked.has(key) || base.plural_conflict || base.parts.length !== 1 ||
          base.names.length !== 1 || base.names[0] !== base.original || lookup(tags, base.tag)?.length !== 1) continue;
      solo.set(key, row);
      const value = variants.get(key);
      if (value) spellings.add(value);
      for (const existing of base.international) if (existing) spellings.add(existing);
    }
    if (spellings.size !== 1) continue;
    const targets = new Map<string, number[]>();
    for (const [key, { base, track }] of solo) {
      const other = (base.tag === "ARTIST" ? "ALBUMARTIST" : "ARTIST") + track;
      const tag = base.tag + "_INTL";
      if (offered.has(key) || !variants.has(other) || solo.get(other)?.base.original !== base.original ||
          base.international.some(Boolean) || lookup(ctx.tags[track] ?? {}, tag)?.some(Boolean) ||
          ctx.removed?.[track]?.includes(tag)) continue;
      if (!targets.has(base.tag)) targets.set(base.tag, []);
      targets.get(base.tag)!.push(track);
    }
    for (const [tag, track_ids] of targets) result.push({ tag, track_ids, value: [...spellings][0]! });
  }
  return result;
}

// A saved confirmation of an already unambiguous solo name must not suppress a
// selected edition spelling. Keep real edits and indivisible provider groups intact.
export function creditOverrides(
  edits: CreditEdit[], bases: AlbumCredit[], proposals: Proposal[], choices: Choices,
) {
  if (!edits.length || !bases.length) return edits;
  const solo = new Set<string>();
  for (const base of bases) {
    if (base.ambiguous || base.plural_conflict || base.parts.length !== 1 || base.names.length !== 1 ||
        base.names[0] !== base.original || base.international.some(Boolean)) continue;
    for (const id of base.track_ids) solo.add(occurrence(base, id));
  }
  const protectedRows = new Set<string>();
  for (const edit of edits) {
    const unchanged = edit.names.length === 1 && edit.names[0] === edit.original && !edit.joins.length &&
      !edit.international.some(Boolean) && !edit.replace_plural && !edit.variant_sources?.some(Boolean);
    for (const id of edit.track_ids) {
      if (!unchanged || !solo.has(occurrence(edit, id))) protectedRows.add(edit.tag + id);
    }
  }
  const selectedVariants = new Set(proposals.flatMap(p =>
    p.scope === "artist" && p.intl && selection(p, choices).checked ? [p.intl.tag + ":" + p.ids.join(",")] : []));
  const useEdition = new Set<string>();
  for (const p of proposals) {
    if (p.scope !== "artist" || !p.replace || !p.online) continue;
    if (!selection(p, choices).checked && !selectedVariants.has(p.tag + ":" + p.ids.join(","))) continue;
    if (p.ids.some(id => protectedRows.has(p.tag + id))) continue;
    for (const id of p.ids) useEdition.add(p.tag + id);
  }
  return edits.flatMap(edit => {
    const track_ids = edit.track_ids.filter(id => !useEdition.has(edit.tag + id));
    return track_ids.length ? [{ ...edit, track_ids }] : [];
  });
}

// Keep the provider's original track sets and proofs, even when a single control covers many offers.
export function groupArtistOffers(review: EditionReview, credits: Occurrence[][]) {
  const owners = new Map<string, string>();
  for (const group of credits) {
    for (const row of group) owners.set(row.base.tag + row.track, group[0]!.key);
  }
  const grouped = new Map<string, Map<string, Proposal[]>>();
  for (const p of review.offers) {
    const keys = new Set(p.ids.map(id => owners.get(p.tag + id)));
    const owner = keys.size === 1 ? owners.get(p.tag + p.ids[0]) ?? "" : "";
    const key = JSON.stringify([p.tag, p.current, p.value, p.online?.name_class, p.online?.alignment,
      p.online?.release, p.online?.source, review.overridden.has(p.key)]);
    if (!grouped.has(owner)) grouped.set(owner, new Map());
    const byValue = grouped.get(owner)!;
    if (!byValue.has(key)) byValue.set(key, []);
    byValue.get(key)!.push(p);
  }
  return grouped;
}

export function ArtistOffers({ review, groups, trackNames }: {
  review: EditionReview;
  groups?: Map<string, Proposal[]>;
  trackNames: Map<number, string>;
}) {
  const t = useT();
  const { choices, change, overridden } = review;
  function toggle(offers: Proposal[], checked: boolean) {
    const next = { ...choices };
    for (const offer of offers) next[offer.key] = { ...selection(offer, choices), checked };
    change(next);
  }
  return groups && <div className="space-y-2 py-2 text-sm">
    {[...groups.values()].map(offers => {
      const first = offers[0]!;
      const online = first.online!;
      const count = offers.filter(p => selection(p, choices).checked).length;
      const blocked = overridden.has(first.key);
      const ids = offers.flatMap(p => p.ids);
      return <div key={first.key} className={`rounded-panel border border-current/15 p-3 ${!blocked && offers.some(p => unreviewedField(p, choices)) ? "norm-attention" : ""}`} data-testid="credit-offer">
        {blocked ? <div className="text-xs">
          <p>{t("norm.creditWins")}</p>
          <p className="mt-1 opacity-75">{SOURCE_NAME[online.source]} · {first.tag} · {first.value}</p>
        </div> : <label className="flex flex-wrap items-center gap-2">
          <input type="checkbox" checked={count === offers.length}
            ref={el => { if (el) el.indeterminate = count > 0 && count < offers.length; }}
            onChange={e => toggle(offers, e.target.checked)} />
          {t(first.replace ? "norm.replaceCredit" : "norm.fillCredit", { tag: first.tag })} <strong>{first.value}</strong>
          <span className="text-xs opacity-80">{SOURCE_NAME[online.source]} · {t("count.track", { n: ids.length })}</span>
        </label>}
        {!blocked && (online.name_class === "review" || online.name_class === "warning") &&
          <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">{t("norm.checkOrder")}</p>}
        <details className="mt-1 text-xs">
          <summary>{t(!blocked && offers.length > 1 ? "norm.individual" : "norm.covered")}</summary>
          {offers.map(p => <div key={p.key} className="my-1">
            <label>
              {!blocked && offers.length > 1 && <input type="checkbox" checked={selection(p, choices).checked}
                onChange={e => toggle([p], e.target.checked)} />}
              {p.current || "—"} · {p.ids.map(id => trackNames.get(id)).join(", ")}
            </label>
            <MatchReasons reasons={p.online?.reasons} />
          </div>)}
        </details>
      </div>;
    })}
  </div>;
}
