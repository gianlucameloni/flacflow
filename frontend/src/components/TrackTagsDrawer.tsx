import { X } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import type { ArtistOutput, ScrobbleCheck, Tags, UsbPreview } from "../api/types";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

export const TRACK_TAGS_DRAWER_ID = "export-track-tags";
export type TrackTagsSide = "source" | "destination";

export function TrackTagsDrawer({ side, label, path, tags, loading, error, gainPending, scrobble, artistOutput, usb, onClose }: {
  side: TrackTagsSide;
  label: string | undefined;
  path: string;
  tags: Tags | undefined;
  loading: boolean;
  error: string | undefined;
  gainPending?: boolean;
  scrobble?: ScrobbleCheck;
  usb?: UsbPreview;
  artistOutput?: ArtistOutput;
  onClose: () => void;
}) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);
  const keys = Object.keys(tags ?? {}).sort((a, b) => a.localeCompare(b));
  const source = side === "source";
  return (
    <aside
      id={TRACK_TAGS_DRAWER_ID}
      className="fixed bottom-[var(--player-h,0px)] right-0 top-[var(--header-h,3.5rem)] z-20 flex w-[min(26rem,100vw)] flex-col border-l border-zinc-200 bg-zinc-50 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950"
      aria-labelledby={`${TRACK_TAGS_DRAWER_ID}-title`}
      data-testid="track-tags-drawer"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <header className="flex items-start justify-between gap-2 border-b border-zinc-200 p-3 dark:border-zinc-800">
        <div className="min-w-0 space-y-1">
          <h2 id={`${TRACK_TAGS_DRAWER_ID}-title`} tabIndex={-1} ref={heading} className="text-sm font-semibold">
            {t(source ? "export.sourceTags" : "export.destinationTags")}
          </h2>
          {label && <Badge>{label}</Badge>}
          <div className="wrap-anywhere font-mono text-xs text-zinc-600 dark:text-zinc-300" data-testid="track-tags-path" title={path}>{path}</div>
        </div>
        <Button iconOnly icon={X} variant="ghost" size="sm" label={t("common.close")} onClick={onClose} data-testid="track-tags-close" />
      </header>
      <div role="region" aria-labelledby={`${TRACK_TAGS_DRAWER_ID}-title`} tabIndex={0} className="min-h-0 flex-1 overflow-auto overscroll-contain p-3">
        <p className="mb-2 text-xs text-zinc-600 dark:text-zinc-400">{t(source ? "export.sourceTagsHint" : "export.destinationTagsHint")}</p>
        {loading ? (
          <p role="status" className="flex items-center gap-2 text-sm"><Spinner /> {t("common.loading")}</p>
        ) : error ? (
          <Alert tone="warn" className="wrap-anywhere">{error}</Alert>
        ) : tags ? (
          <>
            {gainPending && <p className="mb-2 text-xs text-zinc-600 dark:text-zinc-400">{t("export.destinationTagsGainPending")}</p>}
            {usb && (
              <section className="mb-3 space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="target-preview">
                <h3 className="font-semibold">{t("usb.preview")}</h3>
                {!usb.images.length && <p>{t("usb.none")}</p>}
                {usb.images.map((image, i) => <p key={i}>{t("usb.embedded", { width: image.width, height: image.height, size: image.bytes })}</p>)}
                <p>{t(usb.verify ? "usb.verified" : "usb.unverified")}</p>
                <p className="text-zinc-500 dark:text-zinc-400">{t("usb.helpPreview")}</p>
              </section>
            )}
            {artistOutput?.artist_mode && (
              <section className="mb-3 space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="artist-output-summary">
                <h3 className="font-semibold">{t("artistOut.title")}{artistOutput.id3_version && t("artistOut.idVersion", { version: artistOutput.id3_version })}</h3>
                <p>{t(`artistOut.${artistOutput.artist_mode}`)}</p>
                {artistOutput.artist_mode === "credit_list" && (
                  <p className="text-zinc-600 dark:text-zinc-400">{artistOutput.id3_version === "2.3"
                    ? artistOutput.artist_separator ? t("artistOut.singleText") : t("artistOut.noList")
                    : t("artistOut.preview")}</p>
                )}
              </section>
            )}
            {scrobble && (
              <section className="mb-3 space-y-1 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="scrobble-check"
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
            {keys.length === 0 ? (
              <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.trackTagsNone")}</p>
            ) : (
              <dl className="space-y-2" data-testid="track-tags-list">
                {keys.map((k) => (
                  <div key={k} data-tag={k}>
                    <dt className="wrap-anywhere text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{k}</dt>
                    {tags[k]?.map((v, i) => (
                      <dd key={i} className="wrap-anywhere whitespace-pre-wrap text-sm">
                        {/^(ALBUM)?ARTISTS?$/i.test(k) && tags[k]!.length > 1
                          ? <span className="my-0.5 inline-block rounded-chip bg-zinc-200 px-2 py-0.5 dark:bg-zinc-800">{v}</span>
                          : v}
                      </dd>
                    ))}
                  </div>
                ))}
              </dl>
            )}
          </>
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.trackTagsGone")}</p>
        )}
      </div>
    </aside>
  );
}
