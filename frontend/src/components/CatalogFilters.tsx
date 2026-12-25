import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { useT } from "../i18n";
import { type Anchor, Popover, anchorOf } from "./Popover";
import { type CatalogDetails, artistInitials, type catalogOptions } from "./sourceCatalogModel";
import { Button } from "./ui/Button";

export interface CatalogFilterProps {
  genres: string[];
  genreFilter: string[];
  onGenreFilter: (values: string[]) => void;
  options: ReturnType<typeof catalogOptions>;
  available: Set<string>;
  details: CatalogDetails;
  onDetails: (value: CatalogDetails) => void;
}

function Filter({ id, title, description, values, selected, change, label = value => value, available, columns = "grid-cols-1" }: {
  id: string;
  title: string;
  description?: string;
  values: readonly string[];
  selected: string[];
  change: (values: string[]) => void;
  label?: (value: string) => string;
  available?: Set<string>;
  columns?: string;
}) {
  const t = useT();
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const choices = [...new Set([...values, ...selected])];
  const checked = new Set(selected);
  const summary = choices.filter(value => checked.has(value)).map(label).join(", ");
  const letters = id === "artist";
  return <>
    <Button size="sm" className="max-w-full" variant={selected.length ? "primary" : "secondary"}
      aria-description={description} aria-haspopup="dialog" aria-expanded={!!anchor} data-testid={id + "-filter"} title={summary || title}
      onClick={event => setAnchor(anchorOf(event.currentTarget))}>
      {title}
      {summary && <span className="max-w-28 truncate">{summary}</span>}
      <ChevronDown size={14} aria-hidden />
    </Button>
    {anchor && <Popover anchor={anchor} onClose={() => setAnchor(null)} role="dialog" label={title} className="w-80 space-y-2 p-3">
      <div className="font-semibold">{title}</div>
      <div className={`grid max-h-[50dvh] gap-1 overflow-y-auto overscroll-contain ${columns}`}>
        {choices.map(value => {
          const active = checked.has(value);
          const disabled = !active && available && !available.has(value);
          const width = !letters ? "" : value === "other" || value === "unknown" ? "col-span-3"
            : value === "0–9" || value === "#" ? "col-span-2" : "";
          const style = disabled ? "opacity-40" : "cursor-pointer hover:bg-zinc-100 dark:hover:bg-zinc-800";
          return <label key={value} className={`flex items-center gap-1 rounded-chip px-1 py-1.5 text-xs wrap-anywhere ${width} ${style}`}
            title={letters && value === "#" ? t("picker.symbols") : undefined}>
            <input type="checkbox" className="shrink-0 enabled:cursor-pointer" checked={active} disabled={disabled}
              onChange={() => change(active ? selected.filter(v => v !== value) : [...selected, value])} />
            {label(value)}
          </label>;
        })}
      </div>
      <div className="flex justify-between">
        <Button size="sm" disabled={!(available?.size ?? values.length)} onClick={() => change([...(available ?? values)])}>
          {t("workspace.selectAll")}
        </Button>
        <Button size="sm" disabled={!selected.length} onClick={() => change([])}>{t("picker.clearSelection")}</Button>
      </div>
    </Popover>}
  </>;
}

export function CatalogFilters({ options, available, details, onDetails, genres, genreFilter, onGenreFilter }: CatalogFilterProps) {
  const t = useT();
  const { initials, store, year, codec } = details;
  const update = (patch: Partial<CatalogDetails>) => onDetails({ ...details, ...patch });
  return <>
    {(genres.length > 0 || genreFilter.length > 0) && <Filter id="genre" description={t("picker.filterGenreLabel")} title={t("picker.genres")}
      values={genres} selected={genreFilter} change={onGenreFilter} />}
    <Filter id="artist" title={t("picker.artistAZ")} values={artistInitials} available={available} columns="grid-cols-6"
      label={key => key === "unknown" ? t("workspace.unknownArtist") : key === "other" ? t("picker.otherLetters") : key}
      selected={initials} change={initials => update({ initials })} />
    {(options.stores.length > 1 || store.length > 0) && <Filter id="store" description={t("picker.filterStore")} title={t("picker.folders")}
      values={options.stores.map(s => s || "/")} label={s => s === "/" ? t("common.source") : s}
      selected={store} change={store => update({ store })} />}
    {(options.years.length > 1 || year.length > 0) && <Filter id="year" description={t("picker.filterYear")} title={t("picker.years")} columns="grid-cols-3"
      values={options.years.map(y => String(y ?? "unknown"))} label={y => y === "unknown" ? t("picker.unknownYear") : y}
      selected={year} change={year => update({ year })} />}
    {(options.codecs.length > 1 || codec.length > 0) && <Filter id="codec" description={t("picker.filterCodec")} title={t("picker.codecs")} columns="grid-cols-2"
      values={options.codecs} label={c => c.toUpperCase()} selected={codec} change={codec => update({ codec })} />}
  </>;
}
