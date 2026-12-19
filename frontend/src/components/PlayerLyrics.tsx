import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { lyricsSource, parseLrc } from "../audio/lyrics";
import { lookup } from "../grid/tags";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import type { PlayItem } from "./Player";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

export function PlayerLyrics({ item, time, duration, onSeek, onClose, inline = false }: {
  item: PlayItem;
  time: number;
  duration: number;
  onSeek: (sec: number) => void;
  onClose: () => void;
  inline?: boolean;
}) {
  const t = useT();
  const source = lyricsSource(item);
  const workspaceLoaded = useWorkspaceLoaded();
  const fromWorkspace = source?.type === "workspace" && workspaceLoaded;
  const libraryId = source?.type === "library" ? source.id : null;
  const workspace = useQuery({ queryKey: ["all-tracks"], queryFn: api.allTracks, enabled: fromWorkspace });
  const library = useQuery({
    queryKey: ["library", "lyrics", libraryId],
    queryFn: ({ signal }) => api.libraryTrackLyrics(libraryId!, signal),
    enabled: libraryId !== null,
    retry: false,
  });
  const track = fromWorkspace ? workspace.data?.tracks.find((track) => track.id === source.id) : undefined;
  const libraryLyrics = libraryId !== null ? library.data : undefined;
  const synced = libraryLyrics?.synced_lyrics ?? (track && lookup(track.tags, "SYNCEDLYRICS")?.join("\n")) ?? "";
  const plain = libraryLyrics?.lyrics ?? (track && lookup(track.tags, "LYRICS")?.join("\n")) ?? "";
  const lines = useMemo(() => {
    const timed = parseLrc(synced);
    return timed.length ? timed : parseLrc(plain);
  }, [synced, plain]);
  const hasTimed = lines.some((line) => line.text);
  const text = plain.trim() || synced.trim();
  const query = fromWorkspace ? workspace : libraryId !== null ? library : null;
  const active = hasTimed ? lines.findLastIndex((line) => line.time <= time) : -1;
  const activeLine = useRef<HTMLLIElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [follow, setFollow] = useState(true);

  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, []);
  useLayoutEffect(() => {
    if (container.current) container.current.scrollTop = 0;
  }, [item.id, item.sourceTrackId]);
  useLayoutEffect(() => {
    if (!follow || !container.current || !activeLine.current) return;
    const box = container.current;
    const row = activeLine.current;
    const top = row.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
    box.scrollTop = top + (row.clientHeight - box.clientHeight) / 2;
  }, [active, follow, lines]);

  return (
    <section
      id="player-lyrics" aria-labelledby="player-lyrics-title" data-testid="player-lyrics"
      className={`flex flex-col overflow-hidden rounded-(--radius-panel) border border-zinc-200 bg-white dark:border-zinc-700 dark:bg-zinc-900 ${inline
        ? "max-h-64"
        : "absolute inset-x-2 bottom-full mb-2 max-h-[min(60dvh,28rem)] shadow-xl sm:right-4 sm:left-auto sm:w-[min(28rem,calc(100vw-2rem))]"}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="flex items-center gap-3 border-b border-zinc-200 px-3 py-2 dark:border-zinc-700">
        <div className="min-w-0 flex-1">
          <h2 id="player-lyrics-title" tabIndex={-1} ref={heading} className="text-sm font-semibold">{t("player.lyricsTitle")}</h2>
          <p className="truncate text-xs text-zinc-500 dark:text-zinc-400">{item.title}</p>
        </div>
        {hasTimed && (
          <label className="flex shrink-0 items-center gap-1.5 text-xs">
            <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} />
            {t("player.lyricsFollow")}
          </label>
        )}
        <Button icon={X} variant="ghost" size="sm" iconOnly label={t("common.close")} onClick={onClose} />
      </div>
      <div ref={container} className="min-h-0 overflow-y-auto overscroll-contain px-3 py-2 text-sm">
        {query?.isLoading ? (
          <p role="status" className="flex items-center gap-2"><Spinner /> {t("common.loading")}</p>
        ) : query?.isError && !text ? (
          <div className="flex flex-wrap items-center gap-2">
            <p role="status">{t("player.lyricsError")}</p>
            <Button size="sm" onClick={() => void query.refetch()}>{t("common.retry")}</Button>
          </div>
        ) : hasTimed ? (
          <ol className="space-y-1">
            {lines.map((line, index) => {
              if (!line.text) return null;
              const selected = index === active;
              const at = Math.max(0, line.time);
              return (
                <li key={line.time} aria-current={selected ? "true" : undefined} ref={selected ? activeLine : undefined}
                  className={selected ? "rounded bg-indigo-50 font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-100" : ""}>
                  <button type="button" className="flex w-full items-baseline gap-2 rounded px-2 py-1 text-start hover:bg-zinc-500/10"
                    onClick={() => onSeek(duration > 0 ? Math.min(at, duration) : at)}>
                    <span className="w-10 shrink-0 tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(Math.floor(at))}</span>
                    <span className="min-w-0 whitespace-pre-wrap break-words" dir="auto">{line.text}</span>
                  </button>
                </li>
              );
            })}
          </ol>
        ) : text ? (
          <p className="whitespace-pre-wrap break-words px-2 py-1" dir="auto">{text}</p>
        ) : (
          <p role="status" className="px-2 py-1 text-zinc-500 dark:text-zinc-400">{t("player.lyricsEmpty")}</p>
        )}
      </div>
    </section>
  );
}
