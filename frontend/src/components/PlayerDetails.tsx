import { SimilarMusic } from "./SimilarMusic";
import { ArrowDown, ArrowUp, ChartNoAxesCombined, Disc3, ListMusic, Pause, Play, SkipBack, SkipForward, SlidersHorizontal, X } from "lucide-react";
import { useState } from "react";
import { readLibraryPlaylists, saveLibraryPlaylist, writeLibraryPlaylists } from "../audio/libraryPlaylists";
import type { RepeatMode, ShuffleMode } from "../audio/playQueue";
import type { ReplayGainMode } from "../audio/replayGain";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { playItemAudioUrl, usePlayer, usePlayerClock } from "./Player";
import { PlayerLyrics } from "./PlayerLyrics";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function PlayerDetails({ openEq, openSpectrum }: { openEq: () => void; openSpectrum: () => void }) {
  const t = useT();
  const p = usePlayer();
  const { time, duration } = usePlayerClock();
  const [lyrics, setLyrics] = useState(false);
  const [name, setName] = useState("");
  const [playlists, setPlaylists] = useState(readLibraryPlaylists);
  const [failedCover, setFailedCover] = useState<string>();
  const libraryActive = !!p.current?.libraryId;
  const cover = p.current?.coverUrl;

  function save() {
    if (!saveLibraryPlaylist(name, p.queue.entries.map((entry) => entry.item))) {
      toast(t("player.playlistStorageError"), "error");
      return;
    }
    setPlaylists(readLibraryPlaylists());
    setName("");
  }

  function removePlaylist(id: string) {
    if (!writeLibraryPlaylists(readLibraryPlaylists().filter((playlist) => playlist.id !== id))) {
      toast(t("player.playlistStorageError"), "error");
      return;
    }
    setPlaylists(readLibraryPlaylists());
  }

  return <Dialog open size="lg" title={t("player.nowPlaying")} onClose={p.closeDetails} testId="player-details"
    footer={<Button onClick={p.closeDetails}>{t("common.close")}</Button>}>
    {p.current && <>
      <div className="flex items-center gap-4">
        <div className="grid aspect-square w-20 shrink-0 place-items-center overflow-hidden rounded-md bg-zinc-100 text-zinc-400 sm:w-28 dark:bg-zinc-800">
          {cover && cover !== failedCover ? <img src={cover} alt="" onError={() => setFailedCover(cover)} className="h-full w-full object-contain" /> : <Disc3 size={28} aria-hidden />}
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="break-words text-base font-semibold" data-testid="now-playing-title">{p.current.title}</h3>
          <p className="break-words text-sm text-zinc-600 dark:text-zinc-300">{[p.current.artist, p.current.album].filter(Boolean).join(" · ")}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button icon={ListMusic} size="sm" aria-expanded={lyrics} onClick={() => setLyrics(!lyrics)}>{t("player.lyricsTitle")}</Button>
            <Button icon={SlidersHorizontal} size="sm" aria-haspopup="dialog" onClick={openEq}>{t("player.eqTitle")}</Button>
            <Button icon={ChartNoAxesCombined} size="sm" aria-haspopup="dialog" onClick={openSpectrum}>{t("spectrum.compare")}</Button>
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <Button icon={SkipBack} size="sm" variant="ghost" iconOnly label={t("player.previous")} onClick={p.prev}
          disabled={!p.hasPrev && time <= 3} />
        <Button icon={p.playing ? Pause : Play} size="sm" variant="ghost" iconOnly label={t(p.playing ? "player.pause" : "player.play")} onClick={p.toggle} />
        <Button icon={SkipForward} size="sm" variant="ghost" iconOnly label={t("player.next")} onClick={p.next} disabled={!p.hasNext} />
        <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(time)}</span>
        <input type="range" className="min-w-8 flex-1 accent-indigo-600" min={0} max={duration || 1} step={0.1}
          value={Math.min(time, duration || 1)} aria-label={t("player.seek")} onChange={(e) => p.seek(Number(e.target.value))} />
        <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(duration)}</span>
      </div>
      {lyrics && <PlayerLyrics inline key={playItemAudioUrl(p.current)} item={p.current} time={time} duration={duration}
        onSeek={p.seek} onClose={() => setLyrics(false)} />}
      <div className="flex flex-wrap gap-3 text-sm">
        {libraryActive && <>
          <label className="flex items-center gap-2">{t("player.shuffle")}
            <select className="select" value={p.shuffle} onChange={(e) => p.setShuffle(e.target.value as ShuffleMode)}>
              <option value="off">{t("player.modeOff")}</option>
              <option value="tracks">{t("player.shuffleTracks")}</option>
              <option value="albums">{t("player.shuffleAlbums")}</option>
            </select>
          </label>
          <label className="flex items-center gap-2">{t("player.repeatMode")}
            <select className="select" value={p.repeatMode} onChange={(e) => p.setRepeatMode(e.target.value as RepeatMode)}>
              <option value="off">{t("player.modeOff")}</option>
              <option value="all">{t("player.repeatQueue")}</option>
              <option value="one">{t("player.repeatTrack")}</option>
            </select>
          </label>
        </>}
        {!p.current.previewKey && <label className="flex items-center gap-2">{t("player.replayGain")}
          <select className="select" value={p.replayGain} onChange={(e) => p.setReplayGain(e.target.value as ReplayGainMode)}>
            <option value="off">{t("player.modeOff")}</option>
            <option value="track">{t("player.replayGainTrack")}</option>
            <option value="album">{t("player.replayGainAlbum")}</option>
          </select>
        </label>}
      </div>
    </>}
    {p.current?.libraryId && <SimilarMusic key={p.current.libraryId} trackId={p.current.libraryId} artist={p.current.artist} title={p.current.title} />}
    <section aria-labelledby="player-queue-label" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="player-queue-label" className="text-sm font-semibold">{t("player.queue")}</h3>
        {!libraryActive && p.hasLibraryQueue && <Button size="sm" onClick={p.restoreLibraryQueue}>{t("player.restoreLibraryQueue")}</Button>}
      </div>
      {p.queue.entries.length ? <ol className="max-h-64 divide-y divide-zinc-200 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700" data-testid="player-queue">
        {p.queue.entries.map(({ key, item }, index) => {
          const active = p.queue.active === key;
          return <li key={key} aria-current={active ? "true" : undefined} className="flex items-center gap-1 px-2 py-1 aria-current:bg-indigo-50 dark:aria-current:bg-indigo-950">
            <button type="button" className="flex min-w-0 flex-1 items-center gap-2 rounded px-1 py-1 text-start hover:bg-zinc-500/10"
              onClick={() => p.playEntry(key)} aria-label={t(active && p.playing ? "player.queuePause" : "player.queuePlay", { title: item.title })}>
              {active && p.playing ? <Pause size={14} className="shrink-0" /> : <Play size={14} className="shrink-0" />}
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{item.title}</span>
                <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400">{[item.artist, item.album].filter(Boolean).join(" · ")}</span>
              </span>
              <span className="mr-1 text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(item.duration)}</span>
            </button>
            {libraryActive && <>
              <Button icon={ArrowUp} size="sm" variant="ghost" iconOnly label={t("player.queueUp", { title: item.title })}
                disabled={index === 0} onClick={() => p.moveEntry(key, -1)} />
              <Button icon={ArrowDown} size="sm" variant="ghost" iconOnly label={t("player.queueDown", { title: item.title })}
                disabled={index === p.queue.entries.length - 1} onClick={() => p.moveEntry(key, 1)} />
              <Button icon={X} size="sm" variant="ghost" iconOnly label={t("player.queueRemove", { title: item.title })}
                onClick={() => p.removeEntry(key)} />
            </>}
          </li>;
        })}
      </ol> : <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("player.queueEmpty")}</p>}
      {libraryActive && <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <label className="min-w-40 flex-1 text-sm">{t("player.playlistName")}
          <input className="input mt-1 w-full" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
        </label>
        <Button type="submit" disabled={!name.trim()}>{t("player.savePlaylist")}</Button>
      </form>}
    </section>
    {playlists.length > 0 && <section aria-labelledby="player-playlists-label" className="space-y-2">
      <h3 id="player-playlists-label" className="text-sm font-semibold">{t("player.savedPlaylists")}</h3>
      <ul className="divide-y divide-zinc-200 rounded-md border border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700">
        {playlists.map((playlist) => <li key={playlist.id} className="flex flex-wrap items-center justify-between gap-2 px-2 py-1">
          <span className="min-w-0 flex-1 break-words text-sm">{playlist.name} · {t("count.track", { n: playlist.items.length })}</span>
          <Button icon={Play} size="sm" variant="ghost" iconOnly label={t("player.queuePlay", { title: playlist.name })} onClick={() => p.playNow(playlist.items)} />
          <Button icon={X} size="sm" variant="ghost" iconOnly label={t("player.queueRemove", { title: playlist.name })} onClick={() => removePlaylist(playlist.id)} />
        </li>)}
      </ul>
    </section>}
  </Dialog>;
}
