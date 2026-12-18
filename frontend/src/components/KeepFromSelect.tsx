import type { ArchiveKeepFrom } from "../api/types";
import { joinPath, KEEP_FROM_ORDER, keptPath } from "../archivePaths";
import { useT } from "../i18n";
import { ArrowRight } from "lucide-react";

const KEY = { source_root: "archive.keepOptSource", rule_folder: "archive.keepOptRule", artist: "archive.keepOptArtist", album: "archive.keepOptAlbum" } as const;

/**
 * The «keep the path from» choice of an archive rule, in the Settings and in the cleanup page: every option says what
 * it gives (the destination and the kept path of a sample album), with a line that explains the choice and a live example.
 * `sample` is an album folder relative to the source root (a real one when the caller knows it).
 */
export function KeepFromSelect({
  value,
  onChange,
  ruleSource,
  destination,
  sample,
  testId,
  exampleTestId,
  label,
  id,
  disabled,
}: {
  value: ArchiveKeepFrom;
  onChange: (v: ArchiveKeepFrom) => void;
  ruleSource: string;
  destination: string;
  sample?: string;
  testId: string;
  exampleTestId: string;
  label: string;
  id?: string;
  disabled?: boolean;
}) {
  const t = useT();
  const album = sample || [ruleSource, t("archive.samplePath")].filter(Boolean).join("/");
  const dest = destination.trim() || t("archive.noDestinationYet");
  const to = (k: ArchiveKeepFrom) => joinPath(dest, keptPath(album, ruleSource, k));
  // Two choices can agree for the sample but differ for other albums in the group.
  const options = KEEP_FROM_ORDER.filter((k) => k !== "rule_folder" || ruleSource || k === value);
  return (
    <div className="min-w-0 max-w-full space-y-1">
      <select id={id} className="select w-auto max-w-full" value={value} aria-label={label} data-testid={testId} disabled={disabled} onChange={(e) => onChange(e.target.value as ArchiveKeepFrom)}>
        {options.map((k) => (
          <option key={k} value={k}>
            {t(KEY[k], { path: to(k) })}
          </option>
        ))}
      </select>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{value === "artist" ? t("archive.keepArtistHelp") : t("archive.keepHelp")}</p>
      <p className="min-w-0 text-xs" data-testid={exampleTestId}>
        <span className="font-medium">{t("archive.example")}</span>: <span className="break-all font-mono">{album}</span>
        <ArrowRight size={12} aria-hidden className="mx-1 inline text-zinc-500 dark:text-zinc-400" />
        <span className="break-all font-mono text-indigo-700 dark:text-indigo-300">{to(value)}</span>
      </p>
    </div>
  );
}
