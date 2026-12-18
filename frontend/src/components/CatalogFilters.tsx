import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { useT } from "../i18n";
import { type Anchor, Popover, anchorOf } from "./Popover";
import { type CatalogDetails, artistInitials, type catalogOptions } from "./sourceCatalogModel";
import { Button } from "./ui/Button";

export interface CatalogFilterProps {
  options: ReturnType<typeof catalogOptions>;
  available: Set<string>;
  details: CatalogDetails;
  onDetails: (value: CatalogDetails) => void;
}

export function CatalogFilters({ options, available, details, onDetails }: CatalogFilterProps) {
  const t = useT();
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const { initials, store, year, codec } = details;
  const label = (key: string) => key === "unknown" ? t("workspace.unknownArtist")
    : key === "other" ? t("picker.otherLetters") : key;
  const selected = artistInitials.filter(key => initials.includes(key)).map(label);
  const update = (patch: Partial<CatalogDetails>) => onDetails({ ...details, ...patch });
  return (
    <>
      <Button
        size="sm"
        className="h-7 max-w-full"
        variant={initials.length ? "primary" : "secondary"}
        aria-haspopup="dialog"
        aria-expanded={!!anchor}
        data-testid="artist-filter"
        title={selected.join(", ") || t("picker.artistAZ")}
        onClick={(event) => setAnchor(anchorOf(event.currentTarget))}
      >
        {t("picker.artistAZ")}
        {selected.length > 0 && <span className="max-w-28 truncate">{selected.join(", ")}</span>}
        <ChevronDown size={14} aria-hidden />
      </Button>
      {anchor && (
        <Popover anchor={anchor} onClose={() => setAnchor(null)} role="dialog" label={t("picker.artistAZ")} className="w-80 space-y-2 p-3">
          <div className="font-semibold">{t("picker.artistAZ")}</div>
          <div className="grid grid-cols-6 gap-1">
            {artistInitials.map(key => {
              const checked = initials.includes(key);
              const disabled = !checked && !available.has(key);
              const width = key === "other" || key === "unknown" ? "col-span-3" : key === "0–9" || key === "#" ? "col-span-2" : "";
              const style = disabled ? "opacity-40" : "cursor-pointer hover:bg-zinc-100 dark:hover:bg-zinc-800";
              return (
                <label key={key} className={`flex items-center gap-1 rounded px-1 py-1.5 text-xs ${width} ${style}`}
                  title={key === "#" ? t("picker.symbols") : undefined}>
                  <input type="checkbox" checked={checked} disabled={disabled}
                    onChange={() => update({ initials: checked ? initials.filter(k => k !== key) : [...initials, key] })} />
                  {label(key)}
                </label>
              );
            })}
          </div>
          <div className="flex justify-between">
            <Button size="sm" disabled={!available.size} onClick={() => update({ initials: [...available] })}>{t("workspace.selectAll")}</Button>
            <Button size="sm" disabled={!initials.length} onClick={() => update({ initials: [] })}>{t("picker.clearSelection")}</Button>
          </div>
        </Popover>
      )}
      {(options.stores.length > 1 || store) && (
        <select className="input h-7 w-auto max-w-44 py-0 text-xs" aria-label={t("picker.filterStore")} data-testid="store-filter"
          value={store} onChange={e => update({ store: e.target.value })}>
          <option value="">{t("picker.allStores")}</option>
          {store && !options.stores.includes(store === "/" ? "" : store) && <option value={store}>{store === "/" ? t("common.source") : store}</option>}
          {options.stores.map(s => <option key={s} value={s || "/"}>{s || t("common.source")}</option>)}
        </select>
      )}
      {(options.years.length > 1 || year) && (
        <select className="input h-7 w-auto py-0 text-xs" aria-label={t("picker.filterYear")} data-testid="year-filter"
          value={year} onChange={e => update({ year: e.target.value })}>
          <option value="">{t("picker.allYears")}</option>
          {year && !options.years.includes(year === "unknown" ? null : Number(year)) && <option value={year}>{year === "unknown" ? t("picker.unknownYear") : year}</option>}
          {options.years.map(y => <option key={y ?? "unknown"} value={y ?? "unknown"}>{y ?? t("picker.unknownYear")}</option>)}
        </select>
      )}
      {(options.codecs.length > 1 || codec) && (
        <select className="input h-7 w-auto max-w-40 py-0 text-xs" aria-label={t("picker.filterCodec")} data-testid="codec-filter"
          value={codec} onChange={e => update({ codec: e.target.value })}>
          <option value="">{t("picker.allCodecs")}</option>
          {codec && !options.codecs.includes(codec) && <option value={codec}>{codec.toUpperCase()}</option>}
          {options.codecs.map(c => <option key={c} value={c}>{c.toUpperCase()}</option>)}
        </select>
      )}
    </>
  );
}
