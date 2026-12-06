import { AlertTriangle, ChevronDown, ChevronRight, Info, XCircle } from "lucide-react";
import { useState } from "react";
import type { AlbumSummary } from "../api/types";
import { WARNING_LABELS, WARNING_TONE, albumWarnings } from "../lib";
import { Badge, type Tone } from "./ui/Badge";

interface Item {
  key: string;
  text: string;
  tone: Tone;
  tip?: string;
}

/** Every warning of an album as one flat list: tag/cover warnings and the pipeline checks. */
export function albumWarningItems(a: AlbumSummary): Item[] {
  const items: Item[] = albumWarnings(a).map((w) => ({ key: `w:${w}`, text: WARNING_LABELS[w] ?? w, tone: WARNING_TONE[w] ?? "neutral" }));
  for (const [i, c] of a.check_warnings.entries())
    items.push({
      key: `c:${i}`,
      text: `${c.message}${c.count > 1 ? ` (×${c.count})` : ""}`,
      tone: c.severity === "error" ? "error" : c.severity === "info" ? "info" : "warn",
    });
  return items;
}

const ICON = { error: XCircle, warn: AlertTriangle, neutral: Info, info: Info, ok: Info, accent: Info } as const;

/** «5 avvisi ▸»: one collapsible row of chips with icons (never colour alone). */
export function WarningChips({ album }: { album: AlbumSummary }) {
  const items = albumWarningItems(album);
  const [open, setOpen] = useState(false);
  if (items.length === 0) return null;
  const worst: Tone = items.some((i) => i.tone === "error") ? "error" : items.some((i) => i.tone === "warn") ? "warn" : "neutral";
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid="album-warnings">
      <button className="inline-flex items-center gap-1 rounded-full" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Badge tone={worst}>
          {(() => {
            const I = ICON[worst];
            return <I size={12} aria-hidden />;
          })()}
          {items.length} {items.length === 1 ? "avviso" : "avvisi"}
          <Chevron size={12} aria-hidden />
        </Badge>
      </button>
      {open &&
        items.map((i) => {
          const I = ICON[i.tone];
          return (
            <Badge key={i.key} tone={i.tone} title={i.tip}>
              <I size={12} aria-hidden />
              {i.text}
            </Badge>
          );
        })}
    </div>
  );
}
