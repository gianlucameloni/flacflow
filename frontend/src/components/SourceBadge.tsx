import { AudioLines, Disc3, TriangleAlert } from "lucide-react";
import type { SourceKind } from "../api/types";
import { type MsgText, useT } from "../i18n";
import { Badge, type Tone } from "./ui/Badge";

const TONE: Record<SourceKind, Tone> = { lossless: "info", lossy: "accent", mixed: "warn" };
const ICON = { lossless: Disc3, lossy: AudioLines, mixed: TriangleAlert } as const;

/**
 * What the files of an album are (DESIGN 18.15): a badge «Lossless» / «Lossy» / «Mixed» (text, icon and colour
 * differ) followed by the format summary («MP3 320 kbps CBR», «FLAC 24 bit/96 kHz»). The hover text says what it
 * means for the export. `compact` leaves the summary out (a place with little room), `stacked` puts it on its own line (a table cell).
 */
export function SourceBadge({ kind, summary, compact = false, stacked = false }: { kind: SourceKind; summary?: MsgText; compact?: boolean; stacked?: boolean }) {
  const t = useT();
  const Icon = ICON[kind];
  const text = summary ? t.msg(summary) : "";
  const title = kind === "lossy" ? t("source.lossyHint") : kind === "mixed" ? t("source.mixedHint") : t("source.losslessHint");
  return (
    <span className={stacked ? "inline-flex flex-col items-start gap-0.5" : "inline-flex flex-wrap items-center gap-x-1"} data-testid="source-cell" data-source-kind={kind} title={title}>
      <Badge tone={TONE[kind]} data-testid="source-badge">
        <Icon size={12} aria-hidden />
        {t(`source.${kind}`)}
      </Badge>
      {!compact && text !== "" && <span className="text-xs text-zinc-600 dark:text-zinc-400">{!stacked && " · "}{text}</span>}
    </span>
  );
}
