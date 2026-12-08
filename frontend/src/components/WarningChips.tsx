import { useMutation, useQueryClient } from "@tanstack/react-query";
import { tMsg, translate, useT } from "../i18n";
import { AlertTriangle, ChevronDown, ChevronRight, Crop, Equal, Info, XCircle } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary } from "../api/types";
import { WARNING_LABELS, WARNING_TONE, albumWarnings } from "../lib";
import { toastUndoable } from "../hooks/useHistory";
import { toast } from "./Toast";
import { Badge, type Tone } from "./ui/Badge";
import { Button } from "./ui/Button";

interface Item {
  key: string;
  text: string;
  tone: Tone;
  tip?: string;
  /** check_consistency: one-click «Uniforma a X» */
  fix?: { tag: string; values: string[] };
  /** cover_check: one-click «Ritaglia in quadrato» (DESIGN 17.7) */
  crop?: { hash: string; track_ids: number[] };
}

/** «Uniforma a «X»»: overwrite the tag on every track of the album (one undoable changeset). */
export function useUniformFix(album: AlbumSummary) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (fix: { tag: string; values: string[] }) => api.uniformTag(album.id, fix.tag, fix.values),
    onSuccess: (_d, fix) => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("workspace.uniformedTo", { tag: fix.tag, values: fix.values.join(" / ") }));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
}

/** «Ritaglia in quadrato»: the largest centred square of the album's front cover, as one undoable change. */
export function CropButton({ crop }: { crop: { hash: string; track_ids: number[] } }) {
  const t = useT();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.cropPictures({ track_ids: crop.track_ids, hash: crop.hash }),
    onSuccess: () => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("crop.done"));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  return (
    <Button size="sm" icon={Crop} disabled={m.isPending} onClick={() => m.mutate()} data-testid="crop-square" title={t("crop.squareHint")}>
      {t("crop.square")}
    </Button>
  );
}

export const fixLabel = (fix: { values: string[] }) => translate("workspace.uniformTo", { values: fix.values.join(" / ") });

export function FixButton({ album, fix }: { album: AlbumSummary; fix: { tag: string; values: string[] } }) {
  const t = useT();
  const m = useUniformFix(album);
  return (
    <Button size="sm" icon={Equal} disabled={m.isPending} onClick={() => m.mutate(fix)} data-testid="uniform-fix" title={t("workspace.setTagOnAlbum", { tag: fix.tag })}>
      {fixLabel(fix)}
    </Button>
  );
}

/** Every warning of an album as one flat list: tag/cover warnings and the pipeline checks. */
export function albumWarningItems(a: AlbumSummary): Item[] {
  const items: Item[] = albumWarnings(a).map((w) => ({ key: `w:${w}`, text: WARNING_LABELS[w] ?? w, tone: WARNING_TONE[w] ?? "neutral" }));
  for (const [i, c] of a.check_warnings.entries())
    items.push({
      key: `c:${i}`,
      text: `${tMsg(c.message)}${c.count > 1 ? ` (×${c.count})` : ""}`,
      tone: c.severity === "error" ? "error" : c.severity === "info" ? "info" : "warn",
      fix: c.data?.fix,
      crop: c.data?.crop,
    });
  return items;
}

const ICON = { error: XCircle, warn: AlertTriangle, neutral: Info, info: Info, ok: Info, accent: Info } as const;

/** «5 avvisi ▸»: one collapsible row of chips with icons (never colour alone). */
export function WarningChips({ album }: { album: AlbumSummary }) {
  const t = useT();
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
          {t("count.warning", { n: items.length })}
          <Chevron size={12} aria-hidden />
        </Badge>
      </button>
      {open &&
        items.map((i) => {
          const I = ICON[i.tone];
          return (
            <span key={i.key} className="inline-flex flex-wrap items-center gap-1">
              <Badge tone={i.tone} title={i.tip}>
                <I size={12} aria-hidden />
                {i.text}
              </Badge>
              {i.fix && <FixButton album={album} fix={i.fix} />}
              {i.crop && <CropButton crop={i.crop} />}
            </span>
          );
        })}
    </div>
  );
}
