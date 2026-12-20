import { Link } from "@tanstack/react-router";
import { LiveSpectrum, useListeningView } from "./ListeningView";
import { PlayerEqualizer } from "./PlayerEqualizer";
import "./listening.css";
import { PlayerSeek } from "./PlayerSeek";
import { SimilarMusic } from "./SimilarMusic";
import { Activity, AudioLines, GripVertical, Maximize, Minimize, PanelRight, Mic2, ArrowDown, ArrowUp, ChartNoAxesCombined, Disc3, ListMusic, Pause, Play, SkipBack, SkipForward, SlidersHorizontal, X } from "lucide-react";
import { memo, useRef, useState } from "react";
import { MIN_PASSAGE_SECONDS } from "../audio/comparePlayback";
import type { RepeatMode, ShuffleMode } from "../audio/playQueue";
import { ReplayGainSetting } from "./ReplayGainSetting";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { playItemAudioUrl, usePlayer, usePlayerClock } from "./Player";
import { AudioComparison } from "./AudioComparison";
import { PlayerLyrics } from "./PlayerLyrics";
import { PlayerSignalPath } from "./PlayerSignalPath";
import { PlayerCollections, PlayerFavoriteButton } from "./PlayerCollections";
import { SharedFavoriteButton } from "./SharedLibraryCollections";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function PlayerDetails({ openEq, openSpectrum }: { openEq: () => void; openSpectrum: () => void }) {
  const t = useT();
  const p = usePlayer();
  const { time, duration } = usePlayerClock();
  const eqPanel = useRef<HTMLDivElement>(null);
  const [panel, setPanel] = useState("queue");
  const [compact, setCompact] = useState(false);
  const [visual, setVisual] = useState(false);
  const view = useListeningView(p.playing);
  const [comparisonUrl, setComparisonUrl] = useState<string | null>(null);
  const [failedCover, setFailedCover] = useState<string>();
  const libraryActive = !!p.current?.libraryId;
  const cover = p.current?.coverUrl;
  const url = p.current ? playItemAudioUrl(p.current) : null;

  const song = p.current;
  const tabs = [
    ["queue", ListMusic, "player.queue"], ["lyrics", Mic2, "player.lyricsTitle"],
    ["eq", SlidersHorizontal, "player.eqTab"], ["signal", Activity, "player.audioTab"],
  ] as const;
  const art = cover && cover !== failedCover ? cover : undefined;
  return <><Dialog open size="full" title={t("player.nowPlaying")} onClose={p.closeDetails} testId="player-details"
    className={["np-dialog", view.full && "np-full", view.idle && "np-idle"].filter(Boolean).join(" ")}
    headerAside={<div className="flex items-center gap-1">
      {song && <>
        <Button variant="ghost" icon={AudioLines} iconOnly disabled={!p.audioReady} label={t("player.visual")}
          aria-pressed={visual} onClick={() => setVisual(!visual)} />
        <Button variant="ghost" icon={PanelRight} iconOnly label={t(compact ? "player.expand" : "player.compact")}
          aria-pressed={!compact} onClick={() => setCompact(!compact)} />
        <Button variant="ghost" icon={view.full ? Minimize : Maximize} iconOnly label={t(view.full ? "player.exitFull" : "player.fullscreen")} onClick={view.toggle} />
      </>}
      <Button icon={X} variant="ghost" iconOnly label={t("common.close")} onClick={p.closeDetails} />
    </div>}>
    {art && <img alt="" className="np-glow" src={art} />}
    <div className="np-layout" data-solo={compact || !song}>
      {song && <section className="np-deck">
        <div className="np-cover">
          {art ? <img key={art} alt="" src={art} onError={() => setFailedCover(art)} /> : <Disc3 size={84} strokeWidth={1} aria-hidden />}
        </div>
        <h3 data-testid="now-playing-title">{song.title}</h3>
        <p className="np-byline">
          {song.artist && (libraryActive ? <Link to="/library" state={{ libraryDiscography: song.artist }} onClick={p.closeDetails}>{song.artist}</Link> : song.artist)}
          {song.artist && song.album && " · "}
          {song.albumId && !song.previewKey ? <Link to={libraryActive ? "/library/album/$albumId" : "/album/$albumId"}
            params={{ albumId: String(song.albumId) }} onClick={p.closeDetails}>{song.album}</Link> : song.album}
        </p>
        <div className="np-quality">{[song.format, song.bitDepth && song.bitDepth + " bit", song.sampleRate && song.sampleRate / 1000 + " kHz",
          song.size && song.duration > 0 && Math.round(song.size * 8 / song.duration / 1000) + " kbps"].filter(Boolean).join(" · ")}</div>
        {visual && p.audioReady && <LiveSpectrum />}
        <div className="np-actions">
          <div className="flex items-center gap-2">
            <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(time)}</span>
            <PlayerSeek time={time} duration={duration} onSeek={p.seek} className="min-w-8" />
            <span className="text-xs tabular-nums text-zinc-500 dark:text-zinc-400">{formatDuration(duration)}</span>
          </div>
          <div className="np-transport">
            <Button icon={SkipBack} size="sm" variant="ghost" iconOnly label={t("player.previous")} onClick={p.prev}
              disabled={!p.hasPrev && time <= 3} />
            <Button icon={p.playing ? Pause : Play} size="sm" variant="ghost" iconOnly label={t(p.playing ? "player.pause" : "player.play")} onClick={p.toggle} />
            <Button icon={SkipForward} size="sm" variant="ghost" iconOnly label={t("player.next")} onClick={p.next} disabled={!p.hasNext} />
          </div>
          <div className="flex flex-wrap items-center justify-center gap-1">
            {libraryActive && <PlayerFavoriteButton item={song} />}
            <Button icon={ChartNoAxesCombined} size="sm" aria-haspopup="dialog" onClick={openSpectrum}>{t(p.eqSettings.enabled ? "spectrum.compare" : "workspace.spectrogram")}</Button>
            {!song.previewKey && duration >= MIN_PASSAGE_SECONDS && !p.audioUnavailable &&
              <>
                <Button size="sm" disabled={!p.eqSettings.enabled} aria-haspopup="dialog" onClick={() => setComparisonUrl(url)}>{t("comparison.eq")}</Button>
                {!p.eqSettings.enabled && <button type="button" className="text-xs underline underline-offset-2" onClick={() => {
                  setCompact(false);
                  setPanel("eq");
                  requestAnimationFrame(() => eqPanel.current?.querySelector("input")?.focus());
                }}>{t("player.enableEq")}</button>}
              </>}
          </div>
        </div>
      </section>}
      <aside className="np-panel" hidden={compact && !!song}>
        {song && <div className="np-tabs">
          {tabs.map(([id, Icon, key]) => <button key={id} type="button" aria-pressed={panel === id}
            aria-label={id === "signal" ? t("signal.title") : id === "eq" ? t("player.eqTitle") : t(key)}
            onClick={() => setPanel(id)}><Icon size={16} aria-hidden />{t(key)}</button>)}
        </div>}
        <div className="np-content" ref={eqPanel}>
          {song && panel === "lyrics" && <PlayerLyrics inline key={url} item={song} time={time} duration={duration}
            onSeek={p.seek} onClose={() => setPanel("queue")} />}
          {song && panel === "signal" && <PlayerSignalPath key={url} item={song} />}
          {song && panel === "eq" && <PlayerEqualizer onAdvanced={openEq} sampleRate={p.sampleRate} settings={p.eqSettings}
            onChange={p.setEqSettings} volume={p.volume} onVolume={p.setVolume} available={!p.audioUnavailable} onClose={() => setPanel("queue")} />}
          <div hidden={!!song && panel !== "queue"} className="space-y-4">
            <ListeningQueue />
          </div>
        </div>
      </aside>
    </div>
  </Dialog>
    {p.current && comparisonUrl && comparisonUrl === url &&
      <AudioComparison url={comparisonUrl} title={p.current.title} duration={duration} channels={p.current.channels ?? 0}
        initialStart={p.now()} source={{ eq: p.eqSettings }} onClose={() => setComparisonUrl(null)} />}
  </>;
}

// The clock ticks several times per second, even for long queues.
const ListeningQueue = memo(function ListeningQueue() {
  const p = usePlayer();
  const t = useT();
  const song = p.current;
  const libraryActive = !!song?.libraryId;
  const drag = useRef<number | null>(null);
  return <>
    <section aria-labelledby="player-queue-label" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="player-queue-label" className="text-sm font-semibold">{t("count.track", { n: p.queue.entries.length })} · {formatDuration(p.queue.entries.reduce((sum, e) => sum + e.item.duration, 0))}</h3>
        {!libraryActive && p.hasLibraryQueue && <Button size="sm" onClick={p.restoreLibraryQueue}>{t("player.restoreLibraryQueue")}</Button>}
      </div>
      {p.queue.entries.length ? <ol className="np-queue divide-y divide-zinc-200 overflow-auto rounded-md border border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700" data-testid="player-queue">
        {p.queue.entries.map(({ key, item }, index) => {
          const active = p.queue.active === key;
          return <li key={key}
            onDragOver={e => { if (drag.current !== null) { e.preventDefault(); e.currentTarget.dataset.target = "true"; } }}
            onDragLeave={e => { delete e.currentTarget.dataset.target; }}
            onDrop={e => {
              delete e.currentTarget.dataset.target;
              const sourceKey = drag.current;
              if (sourceKey === null) return;
              e.preventDefault();
              const from = p.queue.entries.findIndex(entry => entry.key === sourceKey);
              if (from >= 0 && from !== index) p.moveEntry(sourceKey, index - from);
              drag.current = null;
            }} aria-current={active ? "true" : undefined} className="flex items-center gap-1 px-2 py-1 aria-current:bg-indigo-50 dark:aria-current:bg-indigo-950">
            {libraryActive && <span draggable title={t("player.drag")} className="cursor-grab opacity-60"
              onDragStart={e => { drag.current = key; e.dataTransfer.setData("text/plain", String(key)); }}
              onDragEnd={() => { drag.current = null; }}><GripVertical size={15} /></span>}
            <button type="button" className="flex min-w-0 flex-1 items-center gap-2 rounded px-1 py-1 text-start hover:bg-zinc-500/10"
              onClick={() => p.playEntry(key)} aria-label={t(active && p.playing ? "player.queuePause" : "player.queuePlay", { title: item.title })}>
              {item.coverUrl && <img className="size-8 rounded object-cover" alt="" loading="lazy" src={item.coverUrl} onError={e => { e.currentTarget.hidden = true; }} />}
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
    </section>
    <PlayerCollections />
    {song && <div className="flex flex-wrap gap-3 text-sm">
        {libraryActive && <>
          <label className="flex items-center gap-2">{t("player.shuffle")}
            <select className="select" value={p.shuffle} onChange={(e) => p.setShuffle(e.target.value as ShuffleMode)}>
              <option value="off">{t("player.modeOff")}</option>
              <option value="tracks">{t("player.shuffleTracks")}</option>
              <option value="albums">{t("player.shuffleAlbums")}</option>
            </select>
          </label>
          <label className="flex items-center gap-2" title={t("player.gaplessHelp")}>
            <input type="checkbox" checked={p.gapless} onChange={event => p.setGapless(event.target.checked)} />
            {t("player.gapless")}
          </label>
          <label className="flex items-center gap-2">{t("player.repeatMode")}
            <select className="select" value={p.repeatMode} onChange={(e) => p.setRepeatMode(e.target.value as RepeatMode)}>
              <option value="off">{t("player.modeOff")}</option>
              <option value="all">{t("player.repeatQueue")}</option>
              <option value="one">{t("player.repeatTrack")}</option>
            </select>
          </label>
        </>}
        {!song.previewKey && <ReplayGainSetting />}
    </div>}
    {song?.libraryId && <>
        <SharedFavoriteButton item={song} />
        <SimilarMusic key={song.libraryId} trackId={song.libraryId} artist={song.artist} title={song.title} />
      </>}
  </>;
});
