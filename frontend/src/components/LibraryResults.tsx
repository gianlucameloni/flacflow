import { trackQuality } from "./libraryQuality";
import { Play } from "lucide-react";
import type { LibraryAlbumResult, LibraryTrackResult } from "../api/types";
import { type MessageKey, useT } from "../i18n";
import { formatDuration } from "../lib";
import { LibraryCover } from "./LibraryNotice";
import { libraryPlayTrack } from "./libraryBrowse";
import { usePlayer } from "./Player";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

export const trackColumns = {
  album: "common.album", artist: "builder.artist", albumartist: "library.albumArtist",
  duration: "library.duration", genre: "library.genre", year: "library.year", label: "edition.factLabel",
  format: "library.format", resolution: "library.audioQuality", source: "common.source", path: "library.path",
} as const satisfies Record<string, MessageKey>;
export type TrackColumn = keyof typeof trackColumns;
type Selection = { selected: number[]; toggle: (ids: number[], checked: boolean) => void };

function SelectRow({ id, title, selected, toggle }: Selection & { id: number; title: string }) {
  const t = useT();
  return <input type="checkbox" className="shrink-0" aria-label={t("library.selectItem", { title })}
    checked={selected.includes(id)} onChange={(e) => toggle([id], e.target.checked)} />;
}

function SelectPage({ ids, selected, toggle }: Selection & { ids: number[] }) {
  const t = useT();
  const checked = ids.length > 0 && ids.every((id) => selected.includes(id));
  return <input type="checkbox" aria-label={t("library.selectPage")} checked={checked}
    ref={(node) => { if (node) node.indeterminate = !checked && ids.some((id) => selected.includes(id)); }}
    onChange={(e) => toggle(ids, e.target.checked)} />;
}

const muted = "text-xs text-zinc-500 dark:text-zinc-400";
const cell = "px-3 py-2";

function AlbumFormats({ album }: { album: LibraryAlbumResult }) {
  const t = useT();
  const formats = album.variants?.length ? album.variants.map(v =>
    v.tracks && v.tracks < album.track_count ? `${v.codec} ${v.tracks}/${album.track_count}` : v.format ?? v.codec
  ) : album.formats;
  return <span className="inline-flex max-w-full flex-wrap items-center gap-1">
    {album.copy_count && <Badge tone="info">{t("editions.count", { n: album.edition_count ?? 1, total: album.copy_count })}</Badge>}
    {album.favorite_missing && <Badge tone="warn">{t("editions.offline")}</Badge>}
    {formats.map((format, i) => <span key={format}>{i > 0 && " / "}<Badge className="whitespace-normal wrap-anywhere">{format}</Badge></span>)}
  </span>;
}

function AlbumCardMetadata({ album }: { album: LibraryAlbumResult }) {
  // DATE comes first in the edition summary. Keep the full summary in the album detail and table.
  const parts = album.edition?.split(" · ") ?? [];
  const date = parts[0]?.match(/^(\d{4})(?:[-./]\d{1,2}){0,2}$/);
  if (date && date[1] === album.year) parts.shift();
  const edition = [...parts, album.provider].filter(Boolean).join(" · ");
  return <>
    {album.edition_tag && !album.title.includes(album.edition_tag) &&
      <span className="line-clamp-2 w-full wrap-anywhere text-xs font-semibold">{album.edition_tag}</span>}
    {edition && <span className={`line-clamp-2 w-full break-words ${muted}`}>{edition}</span>}
    <span className={`flex w-full flex-wrap items-center gap-1 ${muted}`}>
      {album.year && <span>{album.year} · </span>}<AlbumFormats album={album} />
    </span>
  </>;
}

export function LibraryAlbumResults({ albums, grid, open, selected, toggle, size, play }: Selection & {
  size: number;
  play: (album: LibraryAlbumResult) => void;
  albums: LibraryAlbumResult[];
  grid: boolean;
  open: (album: LibraryAlbumResult) => void;
}) {
  const t = useT();
  if (!albums.length) return null;
  const ids = albums.map((album) => album.id);
  if (grid) return <>
    <label className="flex items-center gap-2 text-sm"><SelectPage ids={ids} selected={selected} toggle={toggle} />
      {t("library.selectPage")}
    </label>
    <div className="library-sleeves grid gap-4 sm:gap-5" style={{ gridTemplateColumns: `repeat(auto-fill,minmax(min(100%,${size}px),1fr))` }}>
      {albums.map((a) => <article key={a.id} className="group/album relative min-w-0">
        <div className="absolute right-2 top-2 z-10 rounded-control bg-white/95 p-1.5 leading-none shadow-2xs dark:bg-zinc-900/95 [@media(hover:hover)]:opacity-0 group-hover/album:opacity-100 group-focus-within/album:opacity-100 has-checked:opacity-100">
          <SelectRow id={a.id} title={a.title} selected={selected} toggle={toggle} />
        </div>
        {a.available && !a.favorite_missing && <button type="button" className="library-play" onClick={() => play(a)}
          aria-label={t("library.playTrack", { title: a.title })} title={t("library.play")}>
          <Play size={16} fill="currentColor" aria-hidden />
        </button>}
        <button type="button" data-testid="library-album" onClick={() => open(a)}
          className="library-album-link flex w-full flex-col gap-1 rounded-panel text-left text-sm focus-visible:outline-2 focus-visible:outline-indigo-500" title={a.folder}>
          <LibraryCover album={a} />
          <strong className="mt-1 line-clamp-2 w-full break-words">{a.title}</strong>
          <span className="w-full line-clamp-2 wrap-anywhere" title={a.artist}>{a.artist || t("listening.unknownArtist")}</span>
          <AlbumCardMetadata album={a} />
          <span className={muted}>{a.matched_tracks === a.track_count ? t("count.track", { n: a.track_count }) : t("library.matchCount", { n: a.matched_tracks, total: a.track_count })}</span>
          {!a.available && <Badge tone="warn">{t("library.offline")}</Badge>}
        </button>
      </article>)}
    </div>
  </>;
  return <div className="card overflow-x-auto">
    <table className="w-full text-left text-sm">
      <thead><tr className="border-b border-zinc-200 dark:border-zinc-800">
        <th scope="col" className={cell}><SelectPage ids={ids} selected={selected} toggle={toggle} /></th>
        <th scope="col" className={cell}>{t("common.album")}</th>
        <th scope="col" className={cell}>{t("builder.artist")}</th>
        <th scope="col" className={cell}>{t("library.edition")}</th>
        <th scope="col" className={cell}>{t("library.format")}</th>
        <th scope="col" className={cell}>{t("library.matches")}</th>
      </tr></thead>
      <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {albums.map((a) => <tr key={a.id} data-selected={selected.includes(a.id) || undefined} className="data-selected:bg-(--surface-selected)">
          <td className={cell}><SelectRow id={a.id} title={a.title} selected={selected} toggle={toggle} /></td>
          <td className={cell}>
            <button type="button" className="link text-left font-semibold" data-testid="library-album" onClick={() => open(a)}>{a.title}</button>
            {a.year && <div className={muted}>{a.year}</div>}
            {!a.available && <div><Badge tone="warn">{t("library.offline")}</Badge></div>}
          </td>
          <td className={cell}>{a.artist || t("listening.unknownArtist")}</td>
          <td className={cell}>{[a.edition_tag, a.edition, a.provider].filter(Boolean).join(" · ")}</td>
          <td className={cell}><AlbumFormats album={a} /></td>
          <td className={cell}>{t("library.matchCount", { n: a.matched_tracks, total: a.track_count })}</td>
        </tr>)}
      </tbody>
    </table>
  </div>;
}

function trackValue(tr: LibraryTrackResult, column: TrackColumn) {
  switch (column) {
    case "album": return tr.album.title;
    case "artist": return tr.tags.ARTIST?.join(" · ") || tr.artist;
    case "albumartist": return tr.tags.ALBUMARTIST?.join(" · ") || tr.album.artist;
    case "duration": return formatDuration(tr.duration);
    case "genre": return tr.tags.GENRE?.join(" · ");
    case "year": return tr.tags.DATE?.join(" · ");
    case "label": return tr.tags.LABEL?.join(" · ");
    case "format": return tr.format.split(" ", 1)[0];
    case "resolution": return trackQuality(tr) || "—";
    case "source": return [...new Set([...(tr.tags.SOURCE ?? []), ...(tr.tags.PROVIDER ?? []),
      tr.album.provider, tr.album.source].filter(Boolean))].join(" · ");
    case "path": return tr.path;
  }
}

export function LibraryTrackResults({ tracks, columns, open, selected, toggle, playCopy }: Selection & {
  playCopy: (id: number) => void;
  tracks: LibraryTrackResult[];
  columns: TrackColumn[];
  open: (album: LibraryTrackResult["album"], track: number) => void;
}) {
  const t = useT();
  const player = usePlayer();
  if (!tracks.length) return null;
  return <div className="card overflow-x-auto">
    <table className="w-full text-left text-sm">
      <thead><tr className="border-b border-zinc-200 dark:border-zinc-800">
        <th scope="col" className={cell}>
          <SelectPage ids={tracks.map((tr) => tr.id)} selected={selected} toggle={toggle} />
        </th>
        <th scope="col" className={cell}>{t("builder.title")}</th>
        {columns.map((col) => <th scope="col" key={col} className={cell}>{t(trackColumns[col])}</th>)}
      </tr></thead>
      <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {tracks.map((tr) => <tr key={tr.id} data-testid="library-track" aria-current={player.current?.libraryId === tr.id || tr.variants?.some(v => v.id === player.current?.libraryId) ? "true" : undefined} data-selected={selected.includes(tr.id) || undefined}
          className="data-selected:bg-(--surface-selected) aria-current:shadow-[inset_3px_0_var(--accent)]">
          <td className={cell}><SelectRow id={tr.id} title={tr.title} selected={selected} toggle={toggle} /></td>
          <td className={`${cell} min-w-44`}>
            <div className="flex gap-2">
              <Button icon={Play} iconOnly label={t("library.playTrack", { title: tr.title })} size="sm"
                disabled={!tr.available} onClick={() => {
                  const item = libraryPlayTrack(tr, tr.album);
                  player.play(item, [item], 0);
                }} />
              <div><strong>{tr.title}</strong>
                <button type="button" className={`link block text-left ${muted}`} onClick={() => open(tr.album, tr.id)}>
                  {t("library.openAlbum")}
                </button>
                {!tr.available && <Badge tone="warn">{t("library.offline")}</Badge>}
              </div>
            </div>
          </td>
          {columns.map((col) => <td key={col} className={`${cell} break-words`}>
            {col === "format" && tr.variants?.length ? <div className="flex flex-wrap gap-1">
              {tr.variants.map(v => <Button key={v.id} size="sm" className="library-copy"
                aria-label={t("library.playCopy", { title: tr.title, codec: v.codec })}
                aria-current={v.id === tr.id ? "true" : undefined}
                title={t(tr.id === v.id ? "library.preferredCopy" : "library.playCopy", { title: tr.title, codec: v.codec })}
                onClick={() => playCopy(v.id)}>{v.codec}</Button>)}
            </div> : trackValue(tr, col)}
          </td>)}
        </tr>)}
      </tbody>
    </table>
  </div>;
}
