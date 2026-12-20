import { useT } from "../../i18n";
import type { Occurrence } from "../albumCreditDraft";
import { MatchReasons, SOURCE_NAME } from "../intlShared";
import { selection, type Choices, type Proposal } from "./decisions";

export interface EditionReview {
  offers: Proposal[];
  overridden: Set<string>;
  choices: Choices;
  change: (next: Choices) => void;
}

export function selectedCredits(offers: Proposal[], choices: Choices) {
  return offers.flatMap(p => !p.replace && p.online?.credits && selection(p, choices).checked
    ? p.online.credits : []);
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
      return <div key={first.key} className="rounded-lg border border-current/15 p-3" data-testid="credit-offer">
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
