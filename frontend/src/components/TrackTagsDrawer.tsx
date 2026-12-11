import { X } from "lucide-react";
import type { TrackRow } from "../api/types";
import { useT } from "../i18n";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

/**
 * Read-only tags of one file of the export preview (the values the file will be written with: the workspace's, edits
 * included), in a drawer like the side panel of the grids. `destination` is the label of the destination it goes to.
 */
export function TrackTagsDrawer({ track, destination, path, onClose }: { track: TrackRow | undefined; destination: string; path: string; onClose: () => void }) {
  const t = useT();
  const keys = Object.keys(track?.tags ?? {}).sort((a, b) => a.localeCompare(b));
  return (
    <aside
      className="fixed bottom-[var(--player-h,0px)] right-0 top-[var(--header-h,3.5rem)] z-20 flex w-[min(26rem,100vw)] flex-col border-l border-zinc-200 bg-zinc-50 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950"
      aria-label={t("export.trackTags")}
      data-testid="track-tags-drawer"
      onKeyDown={(e) => e.key === "Escape" && onClose()}
    >
      <header className="flex items-start justify-between gap-2 border-b border-zinc-200 p-3 dark:border-zinc-800">
        <div className="min-w-0">
          <div className="text-sm font-medium">{t("export.trackTags")}</div>
          <div className="mt-0.5 flex flex-wrap items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
            <Badge>{destination}</Badge>
            {track && <Badge>{t("export.trackTagsSource", { format: track.format_label || "FLAC" })}</Badge>}
          </div>
          <div className="mt-1 break-all font-mono text-xs text-zinc-600 dark:text-zinc-300" title={path}>
            {path}
          </div>
        </div>
        <Button iconOnly icon={X} variant="ghost" size="sm" label={t("common.close")} onClick={onClose} data-testid="track-tags-close" />
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {!track ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.trackTagsGone")}</p>
        ) : (
          <>
            <p className="mb-2 text-xs text-zinc-500 dark:text-zinc-400">{t("export.trackTagsHint")}</p>
            <dl className="space-y-2" data-testid="track-tags-list">
              {keys.map((k) => (
                <div key={k} data-tag={k}>
                  <dt className="text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{k}</dt>
                  {(track.tags[k] ?? []).map((v, i) => (
                    <dd key={i} className="break-words text-sm">
                      {v}
                    </dd>
                  ))}
                </div>
              ))}
            </dl>
            {keys.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.trackTagsNone")}</p>}
          </>
        )}
      </div>
    </aside>
  );
}
