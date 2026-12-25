import { ChevronRight } from "lucide-react";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export const YEAR_ALBUM_TEMPLATE = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}"; // i18n-ignore (path syntax or example)
export const YEAR_ALBUM_EXAMPLE = "Pink Floyd/[1979] The Wall/Disc 2/01. Hey You"; // i18n-ignore (path syntax or example)

const PRESETS = [
  { id: "year", label: "namingPresets.year", template: YEAR_ALBUM_TEMPLATE, example: YEAR_ALBUM_EXAMPLE },
  {
    id: "album", label: "namingPresets.album",
    template: "{albumartist|artist}/{album}/{multidisc?Disc {disc}/}{track:02}. {title}", // i18n-ignore (path syntax or example)
    example: "Pink Floyd/The Wall/Disc 2/01. Hey You", // i18n-ignore (path syntax or example)
  },
  {
    id: "alphabetical", label: "namingPresets.alphabetical",
    template: "{albumartist|artist|initial}/{albumartist|artist}/{album}/{multidisc?Disc {disc}/}{track:02}. {title}", // i18n-ignore (path syntax or example)
    example: "P/Pink Floyd/The Wall/Disc 2/01. Hey You", // i18n-ignore (path syntax or example)
  },
] as const;

export function NamingPresets({ ext, value, onChange }: { ext: string; value: string; onChange: (template: string) => void }) {
  const t = useT();
  const suffix = ext === "flac_lite" ? "flac" : ext;
  return (
    <details className="group rounded-control border border-zinc-200 dark:border-zinc-700" data-testid={`naming-presets-${ext}`}>
      <summary className="flex cursor-pointer select-none items-center gap-1 rounded-chip px-3 py-2 text-sm font-medium">
        <ChevronRight size={14} aria-hidden className="transition-transform group-open:rotate-90" />
        {t("namingPresets.title")}
      </summary>
      <div className="space-y-2 border-t border-zinc-200 p-3 dark:border-zinc-700">
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("namingPresets.help")}</p>
        <ul className="divide-y divide-zinc-200 dark:divide-zinc-700">
          {PRESETS.map((preset) => (
            <li key={preset.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium">{t(preset.label)}</p>
                <code className="block break-all text-xs">{preset.example}.{suffix}</code>
              </div>
              <Button
                size="sm"
                disabled={value === preset.template}
                aria-label={value === preset.template ? undefined : t("namingPresets.useNamed", { name: t(preset.label) })}
                onClick={() => onChange(preset.template)}
              >
                {t(value === preset.template ? "namingPresets.selected" : "namingPresets.use")}
              </Button>
            </li>
          ))}
        </ul>
      </div>
    </details>
  );
}
