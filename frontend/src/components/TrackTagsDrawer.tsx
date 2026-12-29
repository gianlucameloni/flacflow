import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { type ArtistOutput, destLabel, type ExportPlan, type ScrobbleCheck, type Tags, type UsbPreview } from "../api/types";
import { useT } from "../i18n";
import { baseName, type PreviewRow, rowState } from "./exportPreviewModel";
import { diffTags } from "./exportTagDiff";
import { PlanMessage } from "./PlanMessage";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { FilterChip } from "./ui/FilterChip";
import { PathText } from "./ui/PathText";
import { Loading } from "./ui/QueryState";
import { Segmented } from "./ui/Tabs";

export const TRACK_TAGS_DRAWER_ID = "export-track-tags";
const LONG = 200;

function Value({ tag, values }: { tag: string; values: string[] }) {
  return values.map((value, i) => (
    <dd key={i} className="wrap-anywhere whitespace-pre-wrap text-sm">
      {/^(ALBUM)?ARTISTS?$/i.test(tag) && values.length > 1
        ? <span className="my-0.5 inline-block rounded-chip bg-zinc-200 px-2 py-0.5 dark:bg-zinc-800">{value}</span>
        : value.length > LONG ? <details><summary>{value.slice(0, 80).replace(/\s+/g, " ")}…</summary>{value}</details>
        : value}
    </dd>
  ));
}

/** The tags planned for one output file, next to what its source file contains. */
export function TrackTagsDrawer({ row, album, plan, formats, onFormat, onStep, hasPrevious, hasNext, focusKey, source, planned, loading, error, onClose }: {
  row: PreviewRow;
  album?: string;
  plan: ExportPlan;
  /** the same track in each destination that gets it */
  formats: PreviewRow[];
  onFormat: (row: PreviewRow) => void;
  onStep: (by: number) => void;
  hasPrevious: boolean;
  hasNext: boolean;
  /** changes when the panel is opened from the list, so focus moves to its title */
  focusKey: number;
  source: Tags | undefined;
  planned: (ArtistOutput & { tags: Tags; gain_pending: boolean; scrobble: ScrobbleCheck; usb?: UsbPreview }) | undefined;
  loading: boolean;
  error: string | undefined;
  onClose: () => void;
}) {
  const t = useT();
  const [onlyChanges, setOnlyChanges] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => { heading.current?.focus({ preventScroll: true }); }, [focusKey]);
  // Safari leaves a clicked button unfocused, and an arrow turns off at either end of the list.
  // Keep the focus in the panel, so Escape still closes it.
  const keepFocus = () => {
    const active = document.activeElement;
    if (!active || active === document.body || active.matches(":disabled")) heading.current?.focus({ preventScroll: true });
  };
  useLayoutEffect(keepFocus, [row.id, hasPrevious, hasNext]);
  const diff = useMemo(() => planned && diffTags(source ?? planned.tags, planned.tags, planned.gain_pending), [source, planned]);
  const scrobble = planned?.scrobble;
  const state = rowState(row, plan.ok);
  const list = diff?.tags.filter(tag => !onlyChanges || tag.change !== "same") ?? [];
  return (
    <aside
      id={TRACK_TAGS_DRAWER_ID}
      className="fixed overflow-y-auto overscroll-contain bottom-[var(--player-h,0px)] right-0 top-[var(--header-h,3.5rem)] z-20 flex w-[min(26rem,100vw)] flex-col border-l border-zinc-200 bg-zinc-50 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950"
      aria-labelledby={`${TRACK_TAGS_DRAWER_ID}-title`}
      data-testid="track-tags-drawer"
      onClick={keepFocus}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <header className="shrink-0 space-y-2 border-b border-zinc-200 p-3 dark:border-zinc-800">
        <div className="flex items-center gap-1">
          <h2 id={`${TRACK_TAGS_DRAWER_ID}-title`} tabIndex={-1} ref={heading} className="min-w-0 flex-1 text-sm font-semibold">
            {t(state === "skip" ? "tagsPanel.skipTitle" : "export.destinationTags")}
          </h2>
          <Button iconOnly icon={ChevronLeft} variant="ghost" size="sm" label={t("tagsPanel.previous")} disabled={!hasPrevious} onClick={() => onStep(-1)} />
          <Button iconOnly icon={ChevronRight} variant="ghost" size="sm" label={t("tagsPanel.next")} disabled={!hasNext} onClick={() => onStep(1)} />
          <Button iconOnly icon={X} variant="ghost" size="sm" label={t("common.close")} onClick={onClose} data-testid="track-tags-close" />
        </div>
        {formats.length > 1 ? (
          <Segmented size="sm" label={t("tagsPanel.format")} value={row.destination}
            onChange={(destination) => onFormat(formats.find(format => format.destination === destination)!)}
            items={formats.map(format => ({ value: format.destination, label: destLabel(format.destination, plan.labels) }))} />
        ) : <Badge>{destLabel(row.destination, plan.labels)}</Badge>}
      </header>
      <div key={row.id} role="region" aria-labelledby={`${TRACK_TAGS_DRAWER_ID}-title`} tabIndex={0} className="min-h-40 flex-1 space-y-3 overflow-auto p-3">
        <div className="wrap-anywhere">
          <p className="font-semibold">{baseName(row.path || row.src_rel)}</p>
          {album && <p className="text-sm text-zinc-600 dark:text-zinc-400">{album}</p>}
        </div>
        <details open={row.exists || !!row.errors.length || !row.path} className="space-y-1 text-xs text-zinc-600 dark:text-zinc-400">
          <summary>{t("tagsPanel.paths")}</summary>
          <div data-testid="track-tags-path">
            {row.path ? <PathText path={`${(plan.bases[row.destination] ?? "").replace(/\/+$/, "")}/${row.path}`} /> : t("export.noPath")}
          </div>
          <p className="wrap-anywhere" data-testid="track-tags-source">{t("tagsPanel.source", { path: row.src_rel })}</p>
        </details>
        {state === "skip" && <Alert tone="info">{t("tagsPanel.skipNote")}</Alert>}
        {state === "replace" && <Alert tone="warn">{t("tagsPanel.replaceNote")}</Alert>}
        {!plan.ok && <p className="text-xs">{t("preview.conditional")}</p>}
        {(row.errors.length > 0 || row.warnings.length > 0) && (
          <div className="text-xs">
            {row.errors.map((msg, i) => <PlanMessage key={`e${i}`} msg={msg} tone="error" />)}
            {row.warnings.map((msg, i) => <PlanMessage key={`w${i}`} msg={msg} tone="warn" />)}
          </div>
        )}
        {error ? <Alert tone="warn" className="wrap-anywhere">{error}</Alert> : loading || !planned || !diff ? <Loading /> : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-600 dark:text-zinc-400">
              {source && <span data-testid="track-tags-count">{t("tagsPanel.count", { total: diff.tags.length, n: diff.different })}
                {diff.dropped.length > 0 && ` · ${t("tagsPanel.omitted", { n: diff.dropped.length })}`}
              </span>}
              {source && <FilterChip active={onlyChanges} onClick={() => setOnlyChanges(!onlyChanges)}>{t("tagsPanel.onlyChanges")}</FilterChip>}
            </div>
            {list.length === 0 ? diff.dropped.length === 0 && (
              <p className="text-sm text-zinc-500 dark:text-zinc-400">{t(diff.tags.length ? "tagsPanel.noChanges" : "export.trackTagsNone")}</p>
            ) : (
              <dl className="space-y-1" data-testid="track-tags-list">
                {list.map((tag) => (
                  <div key={tag.key} data-tag={tag.key} data-change={tag.change}
                    className={`border-l-2 py-0.5 pl-2 ${tag.change === "same" ? "border-transparent" : "border-(--modified) bg-(--surface-raised)"}`}>
                    <dt className="flex flex-wrap justify-between gap-x-2 pr-2 text-xs tracking-wide text-zinc-500 dark:text-zinc-400">
                      <span className="wrap-anywhere uppercase">{tag.key}</span>
                      {tag.change !== "same" && <span className="text-(--modified)">{t(tag.change === "added" ? "tagsPanel.added" : "tagsPanel.changed")}</span>}
                    </dt>
                    <Value tag={tag.key} values={tag.values} />
                    {tag.before && <dd data-before className="line-clamp-3 wrap-anywhere text-xs text-zinc-500 dark:text-zinc-400">{t("tagsPanel.before", { value: tag.before.join(" · ") })}</dd>}
                  </div>
                ))}
              </dl>
            )}
            {planned.gain_pending && <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("export.destinationTagsGainPending")}</p>}
            {diff.dropped.length > 0 && (
              <section className="space-y-1" data-testid="track-tags-dropped">
                <h3 className="text-xs font-semibold">{t("tagsPanel.dropped", { n: diff.dropped.length })}</h3>
                <dl className="space-y-1 pl-2.5 text-zinc-600 dark:text-zinc-400">
                  {diff.dropped.map((tag) => (
                    <div key={tag.key} data-dropped={tag.key}>
                      <dt className="wrap-anywhere text-xs uppercase tracking-wide">{tag.key}</dt>
                      <Value tag={tag.key} values={tag.values} />
                    </div>
                  ))}
                </dl>
              </section>
            )}
            {planned.usb && (
              <section className="space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="target-preview">
                <h3 className="font-semibold">{t("usb.preview")}</h3>
                {!planned.usb.images.length && <p>{t("usb.none")}</p>}
                {planned.usb.images.map((image, i) => <p key={i}>{t("usb.embedded", { width: image.width, height: image.height, size: image.bytes })}</p>)}
                <p>{t(planned.usb.verify ? "usb.verified" : "usb.unverified")}</p>
                <p className="text-zinc-500 dark:text-zinc-400">{t("usb.helpPreview")}</p>
              </section>
            )}
            {planned.artist_mode && (
              <section className="space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="artist-output-summary">
                <h3 className="font-semibold">{t("artistOut.title")}{planned.id3_version && t("artistOut.idVersion", { version: planned.id3_version })}</h3>
                <p>{t(`artistOut.${planned.artist_mode}`)}</p>
                {planned.artist_mode === "credit_list" && (
                  <p className="text-zinc-600 dark:text-zinc-400">{planned.id3_version === "2.3"
                    ? planned.artist_separator ? t("artistOut.singleText") : t("artistOut.noList")
                    : t("artistOut.preview")}</p>
                )}
              </section>
            )}
            {scrobble && (
              <section className="space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="scrobble-check"
                aria-label={t("export.scrobbleTitle")}>
                <h3 className="font-semibold">{t("export.scrobbleTitle")}</h3>
                {scrobble.missing.length > 0 && (
                  <p className="text-amber-700 dark:text-amber-400">{t("export.scrobbleMissing", { tags: scrobble.missing.join(", ") })}</p>
                )}
                {scrobble.composed.length > 0 && (
                  <p className="text-amber-700 dark:text-amber-400">{t("export.scrobbleComposed", { tags: scrobble.composed.join(", ") })}</p>
                )}
                {scrobble.missing.length === 0 && scrobble.composed.length === 0 && <p>{t("export.scrobblePresent")}</p>}
                <p className="text-zinc-600 dark:text-zinc-400">{t("export.scrobbleHelp")}</p>
              </section>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
