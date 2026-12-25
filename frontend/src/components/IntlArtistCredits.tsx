import type { ReactNode } from "react";
import type { IntlArtistCredit, IntlCreditEdit } from "../api/types";
import { hasCjk } from "../grid/intl";
import { chipText } from "./intlShared";
import { useT } from "../i18n";

export interface ArtistCreditDraft {
  separators: Record<number, number[]>;
  names: Record<string, string>;
}

export const emptyArtistCreditDraft: ArtistCreditDraft = { separators: {}, names: {} };

const nameKey = (name: string) => name.trim().normalize("NFC").toLowerCase();
const equal = <T,>(a: T[], b: T[]): boolean => a.length === b.length && a.every((v, i) => v === b[i]);

function divide(parts: string[], separators: number[]): string[] {
  const result = [];
  let start = 0;
  for (const i of separators) {
    result.push(parts.slice(start, i).join(""), parts[i]!);
    start = i + 1;
  }
  result.push(parts.slice(start).join(""));
  return result;
}

const namesOf = (parts: string[]) => parts.filter((_, i) => i % 2 === 0);

function toggleSeparator(separators: number[], i: number): number[] {
  return separators.includes(i) ? separators.filter((x) => x !== i) : [...separators, i].sort((a, b) => a - b);
}

export function artistCreditReview(credits: IntlArtistCredit[], draft: ArtistCreditDraft) {
  const stored = new Map<string, Set<string>>();
  const names = new Map<string, string>();
  const rows = credits.map((credit, index) => {
    const separators = draft.separators[index] ?? credit.separators;
    const parts = divide(credit.parts, separators);
    const oldNames = namesOf(divide(credit.parts, credit.separators));
    const existing = new Map<string, string>();
    oldNames.forEach((name, i) => {
      const key = nameKey(name);
      const value = credit.international[i];
      if (!value) return;
      existing.set(key, value);
      const variants = stored.get(key) ?? new Set<string>();
      variants.add(value);
      stored.set(key, variants);
    });
    const artists = namesOf(parts);
    if (!credit.ambiguous) for (const name of artists) names.set(nameKey(name), name.trim());
    return { credit, index, parts, separators, artists, existing, changed: !equal(separators, credit.separators) };
  });

  const nameRows = new Map([...names].filter(([key, name]) => hasCjk(name) || stored.has(key) || rows.some(({credit}) => credit.suggestions?.[name]?.some(c => c.edition_style))).map(([key, name]) => {
    const variants = [...(stored.get(key) ?? [])];
    const fallback = variants.length === 1 ? variants[0]! : "";
    const suggestions = rows.flatMap(({ credit, artists }) =>
      !credit.ambiguous && artists.some((person) => nameKey(person) === key) ? credit.suggestions?.[name] ?? [] : []);
    const alternatives = [...new Map(suggestions.map((candidate) => [candidate.value, candidate])).values()];
    return [key, { key, name, alternatives, value: draft.names[key] ?? fallback, mixed: variants.length > 1 && draft.names[key] === undefined }];
  }));

  const edits: IntlCreditEdit[] = [];
  const previews = rows.map((row) => {
    const { credit, separators, artists, changed } = row;
    const values = artists.map((name, i) => {
      const key = nameKey(name);
      if (credit.ambiguous) return credit.international[i] ?? "";
      const typed = draft.names[key];
      if (typed !== undefined) return typed.trim();
      return changed ? row.existing.get(key) ?? nameRows.get(key)?.value ?? "" : credit.international[i] ?? "";
    });
    if (!credit.ambiguous && (changed || !equal(values, credit.international))) {
      edits.push({ tag: credit.tag, track_ids: credit.track_ids, original: credit.original, value: values, credit_separators: separators });
    }
    return { ...row, values };
  });
  return { names: [...nameRows.values()], previews, edits };
}

export function IntlArtistCredits({ review, draft, previewFor, onChange, disabled }: {
  review: ReturnType<typeof artistCreditReview>;
  draft: ArtistCreditDraft;
  previewFor: (tag: IntlArtistCredit["tag"], trackIds: number[], name: string, hasAlternate: boolean) => ReactNode;
  onChange: (draft: ArtistCreditDraft) => void;
  disabled?: boolean;
}) {
  const t = useT();
  return (
    <div className="space-y-3" data-testid="intl-artist-editor">
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("intlReview.artistSplitHelp")}</p>
      <ul className="space-y-1">
        {review.previews.map(({ credit, index, parts, separators, values }) => {
          const alternate = parts.map((part, i) => i % 2 === 0
            ? part.replace(part.trim(), (name) => values[i / 2] || name)
            : part).join("");
          return (
            <li key={index} className="rounded-chip border border-zinc-200 p-2 dark:border-zinc-700" data-testid="intl-artist-credit" data-tag={credit.tag} data-original={credit.original}>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{credit.tag}</span>
                <span className="whitespace-pre-wrap [overflow-wrap:anywhere]">
                  {credit.ambiguous && <span className="text-amber-700">{t("metadata.loss.ambiguous_credit")} </span>}
                  {credit.parts.map((part, i) => {
                    if (i % 2 === 0) return <span key={i}>{part}</span>;
                    const next = toggleSeparator(separators, i);
                    return (
                      <button
                        key={i}
                        type="button"
                        className="rounded-chip px-0.5 text-indigo-700 underline decoration-dotted underline-offset-2 aria-pressed:bg-indigo-100 aria-pressed:decoration-solid disabled:opacity-50 dark:text-indigo-300 dark:aria-pressed:bg-indigo-950"
                        aria-label={t("intlReview.artistBoundary", { mark: part.trim(), n: (i + 1) / 2, credit: credit.original })}
                        aria-pressed={separators.includes(i)}
                        disabled={disabled || credit.ambiguous || !namesOf(divide(credit.parts, next)).every((name) => name.trim())}
                        data-testid="intl-artist-separator"
                        onClick={() => onChange({ ...draft, separators: { ...draft.separators, [index]: next } })}
                      >
                        {part}
                      </button>
                    );
                  })}
                </span>
                {credit.track_ids.length > 1 && <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("intlReview.onTracks", { n: credit.track_ids.length })}</span>}
              </div>
              {values.some(Boolean) && (
                <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-zinc-600 dark:text-zinc-400">
                  <dt className="font-mono">{credit.tag + "_INTL"}</dt>
                  <dd className="whitespace-pre-wrap [overflow-wrap:anywhere]" data-testid="intl-artist-alternate">{alternate}</dd>
                </dl>
              )}
              {previewFor(credit.tag, credit.track_ids, credit.original, values.some(Boolean) || credit.international.some(Boolean))}
            </li>
          );
        })}
      </ul>
      {review.names.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-2">
          {review.names.map(({ key, name, value, mixed, alternatives }) => (
            <div key={key} className="flex min-w-0 flex-col gap-1 text-sm">
              <span>{name}</span>
              <input
                className="input !py-1"
                aria-label={t("intlReview.resultFor", { name })}
                placeholder={mixed ? t("intlReview.artistMixed") : undefined}
                data-testid="intl-artist-name"
                disabled={disabled}
                value={value}
                onChange={(e) => onChange({ ...draft, names: { ...draft.names, [key]: e.target.value } })}
              />
              {alternatives.map((candidate) => <button key={candidate.value} type="button" className="link text-left text-xs" disabled={disabled}
                onClick={() => onChange({ ...draft, names: { ...draft.names, [key]: candidate.value } })}>
                {candidate.value} · {chipText(candidate)}
              </button>)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
