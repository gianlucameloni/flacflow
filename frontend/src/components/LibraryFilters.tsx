import { useState } from "react";
import { ListFilter, X } from "lucide-react";
import { libraryFacets, type LibraryFacet, type LibraryFacetValue, type LibraryFilters as FilterValues } from "../api/types";
import { type MessageKey, useT } from "../i18n";
import { Button } from "./ui/Button";

export const libraryFacetLabels = {
  artist: "builder.artist", genre: "library.genre", year: "library.year", label: "edition.factLabel",
  format: "library.format", resolution: "library.resolution", source: "common.source", missing: "library.missingMetadata",
} as const satisfies Record<LibraryFacet, MessageKey>;

const missingLabels: Record<string, MessageKey> = {
  art: "library.art", title: "builder.title", artist: "builder.artist", album: "common.album",
  albumartist: "library.albumArtist", genre: "library.genre", label: "edition.factLabel", year: "library.year",
};

function display(t: ReturnType<typeof useT>, field: LibraryFacet, option: LibraryFacetValue) {
  if (field === "missing" && missingLabels[option.key]) return t(missingLabels[option.key]!);
  if (field === "source" && option.key === "export") return t("library.export");
  if (field === "source" && option.key === "reference") return t("library.reference");
  return option.value;
}

function Facet({ open, toggle, field, options, selected, change }: {
  open: boolean;
  toggle: (open: boolean) => void;
  field: LibraryFacet;
  options: LibraryFacetValue[];
  selected: string[];
  change: (next: string[]) => void;
}) {
  const t = useT();
  const [text, setText] = useState("");
  const [limit, setLimit] = useState(24);
  const label = t(libraryFacetLabels[field]);
  // Keep a saved or active filter removable when the index no longer contains its value.
  const choices = [
    ...selected.map((key) => options.find((option) => option.key === key) ?? { key, value: key, tracks: 0 }),
    ...options.filter((option) => !selected.includes(option.key)),
  ].filter((option) => selected.includes(option.key) || display(t, field, option).toLocaleLowerCase().includes(text.trim().toLocaleLowerCase()));
  return <details open={open} onToggle={event => toggle(event.currentTarget.open)} className="min-w-0 rounded-control border border-zinc-200 px-2 py-1.5 dark:border-zinc-700">
    <summary className="cursor-pointer break-words text-sm font-medium">{label}{selected.length ? ` (${selected.length})` : ""}</summary>
    {options.length > 24 && <input className="input my-2 w-full" type="search" value={text}
      aria-label={t("library.searchFacet", { field: label })} placeholder={t("library.searchFacet", { field: label })}
      onChange={(e) => { setText(e.target.value); setLimit(24); }} />}
    {!choices.length && <p className="my-1 text-xs text-zinc-500 dark:text-zinc-400">{t("library.noValues")}</p>}
    <ul className="max-h-56 space-y-1 overflow-y-auto py-1">
      {choices.slice(0, limit).map((option) => <li key={option.key}>
        <label className="flex items-start gap-2 break-all text-sm">
          <input type="checkbox" className="mt-1 shrink-0" checked={selected.includes(option.key)}
            disabled={!selected.includes(option.key) && selected.length >= 100}
            onChange={(e) => change(e.target.checked ? [...selected, option.key] : selected.filter((v) => v !== option.key))} />
          <span>{display(t, field, option)} <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">({option.tracks})</span></span>
        </label>
      </li>)}
      {choices.length > limit && <li><Button size="sm" variant="ghost" onClick={() => setLimit(limit + 48)}>
        {t("library.moreValues")}
      </Button></li>}
    </ul>
  </details>;
}

export function LibraryFilters({ expanded, toggle, options, values, change }: {
  expanded: string[];
  toggle: (field: string, open: boolean) => void;
  options?: Record<LibraryFacet, LibraryFacetValue[]>;
  values: FilterValues;
  change: (next: FilterValues) => void;
}) {
  const t = useT();
  const active = Object.values(values).reduce((total, entries) => total + entries.length, 0);
  return <>
  <details open={expanded.includes("filters")} onToggle={event => toggle("filters", event.currentTarget.open)} className="card px-3 py-1.5" data-testid="library-filters">
    <summary className="cursor-pointer text-sm font-medium">
      <ListFilter aria-hidden size={16} className="mr-2 inline align-text-bottom" />
      {t("library.filters")}{active > 0 && ` (${active})`}
    </summary>
    <div className="my-2 flex flex-wrap items-center justify-between gap-2">
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("library.filterHelp")}</p>
      {active > 0 && <Button size="sm" variant="ghost" onClick={() => change({})}>{t("library.clearFilters")}</Button>}
    </div>
    <div className="grid items-start gap-2 sm:grid-cols-2 lg:grid-cols-4">
      {libraryFacets.map((field) => <Facet key={field} open={expanded.includes(field)} toggle={open => toggle(field, open)} field={field} options={options?.[field] ?? []} selected={values[field] ?? []}
        change={(next) => change({ ...values, [field]: next })} />)}
    </div>
  </details>
  {active > 0 && <div className="flex flex-wrap gap-2">
    {libraryFacets.flatMap(field => (values[field] ?? []).map(key => {
      const match = options?.[field].find(option => option.key === key);
      const label = display(t, field, match ?? { key, value: key, tracks: 0 });
      return <Button key={field + key} size="sm" icon={X} title={t("library.removeScope", { value: label })}
        onClick={() => change({ ...values, [field]: values[field]?.filter(item => item !== key) })}>
        {t(libraryFacetLabels[field])} · {label}
      </Button>;
    }))}
  </div>}
  </>;
}
