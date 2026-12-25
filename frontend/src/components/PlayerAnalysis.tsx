import { Activity, AudioLines, ChartNoAxesCombined, Pause, Play, SkipBack, SkipForward, SlidersHorizontal, Volume2, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { MIN_PASSAGE_SECONDS } from "../audio/comparePlayback";
import { AudioComparison } from "./AudioComparison";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { playItemAudioUrl, type PlayItem, usePlayer, usePlayerClock } from "./Player";
import { PlayerEqualizer } from "./PlayerEqualizer";
import { PlayerSeek } from "./PlayerSeek";
import { PlayerSignalPath } from "./PlayerSignalPath";
import { PlayerSpectrum } from "./PlayerSpectrumDialog";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { TabPanel, Tabs } from "./ui/Tabs";
import "./playerAnalysis.css";

export type AnalysisTab = "eq" | "compare" | "spectrum" | "signal";

interface Props {
  item: PlayItem;
  tab: AnalysisTab;
  onTab: (tab: AnalysisTab) => void;
  onClose: () => void;
}

export function PlayerAnalysis({ item, tab, onTab, onClose }: Props) {
  const t = useT();
  const p = usePlayer();
  const { time, duration } = usePlayerClock();
  const length = duration || item.duration;
  const id = useId();
  const spectrumSeek = useRef<(at: number) => void>(null);
  const url = playItemAudioUrl(item);
  const [loopActive, setLoopActive] = useState(false);
  const [blind, setBlind] = useState(false);
  const [profile, setProfile] = useState("");
  const [entry, setEntry] = useState(p.queue.active);
  const canCompare = !item.previewKey && !p.audioUnavailable && length >= MIN_PASSAGE_SECONDS;
  const comparing = tab === "compare" && canCompare && entry === p.queue.active;
  // A queue change ends the loop without starting one on the next track.
  useEffect(() => {
    if (tab === "compare" && !comparing) onTab("eq");
  }, [tab, comparing, onTab]);

  const { setListenMode } = p;
  const auditioning = tab === "eq" || tab === "compare";
  useEffect(() => {
    if (auditioning) return () => setListenMode("normal");
  }, [auditioning, setListenMode]);
  const change = (next: AnalysisTab) => {
    if (next === "compare") setEntry(p.queue.active);
    onTab(next);
    const button = document.getElementById(id + "-tab-" + next);
    button?.focus({ preventScroll: true });
    button?.closest("dialog")?.querySelector("[data-dialog-body]")?.scrollTo(0, 0);
  };
  const transport = <div className="analysis-transport">
    <div className="flex items-center gap-1">
      <Button variant="ghost" icon={SkipBack} iconOnly label={t("player.previous")} onClick={p.prev} disabled={!p.hasPrev && time <= 3} />
      <Button variant="primary" icon={p.playing ? Pause : Play} iconOnly label={t(p.playing ? "player.pause" : "player.play")} onClick={p.toggle} />
      <Button variant="ghost" icon={SkipForward} iconOnly label={t("player.next")} onClick={p.next} disabled={!p.hasNext} />
    </div>
    <div className="analysis-position flex min-w-0 items-center gap-2">
      <PlayerSeek time={time} duration={length} step={0.05} onSeek={at => (spectrumSeek.current ?? p.seek)(at)}
        className="min-w-0" testId={tab === "spectrum" ? "spectrum-seek" : "analysis-seek"} />
      <span className="text-xs tabular-nums">{formatDuration(time)} / {formatDuration(length)}</span>
    </div>
    <label className="flex min-w-0 items-center gap-2">
      <Volume2 size={16} aria-hidden />
      <input type="range" min={0} max={100} value={Math.round(p.volume * 100)} className="min-w-0 w-full"
        aria-label={t("player.eqVolume", { n: Math.round(p.volume * 100) })} onChange={e => p.setVolume(Number(e.target.value) / 100)} />
    </label>
  </div>;
  return <Dialog open size="xl" className="player-analysis" title={t("player.analysis")} onClose={onClose}
    testId={tab === "spectrum" ? "player-spectrum-dialog" : "player-eq"}
    headerAside={<>
      <Button className="absolute right-3 top-2" variant="ghost" icon={X} iconOnly label={t("common.close")} onClick={onClose} />
      <div className="analysis-track flex items-center gap-3 py-2">
        {item.coverUrl && <img alt="" className="size-12 rounded-control object-cover" src={item.coverUrl} />}
        <div className="min-w-0">
          <div className="truncate font-semibold text-zinc-900 dark:text-zinc-100">{item.title}</div>
          <div className="truncate">{[item.artist, item.album].filter(Boolean).join(" · ")}</div>
        </div>
        <span className="ml-auto hidden shrink-0 text-xs tabular-nums sm:block">
          {[item.format, item.sampleRate && item.sampleRate / 1000 + " kHz", item.bitDepth && item.bitDepth + " bit"].filter(Boolean).join(" · ")}
        </span>
      </div>
      <Tabs<AnalysisTab> manual idPrefix={id} label={t("player.analysis")} value={tab} onChange={change}
        className="analysis-tabs" items={[
          { value: "eq", disabled: blind, label: <><SlidersHorizontal size={15} aria-hidden />{t("player.eqTitle")}</> },
          { value: "compare", disabled: !canCompare, label: <><AudioLines size={15} aria-hidden />{t("comparison.tab")}</> },
          { value: "spectrum", disabled: blind, label: <><ChartNoAxesCombined size={15} aria-hidden />{t("workspace.spectrogram")}</> },
          { value: "signal", disabled: blind, label: <><Activity size={15} aria-hidden />{t("signal.title")}</> },
        ]} />
    </>} footer={comparing && loopActive ? null : transport}>
    {/* Keep draft fields alive across tab changes. Mount expensive analysis only on demand. */}
    <div hidden={tab !== "eq"} id={id + "-panel-eq"} aria-labelledby={id + "-tab-eq"} role="tabpanel">
      <PlayerEqualizer live={tab==="eq" && !!p.sampleRate} embedded onCompare={canCompare ? () => change("compare") : undefined}
        onProfileChange={setProfile} sampleRate={p.sampleRate} settings={p.eqSettings} onChange={p.setEqSettings}
        bypass={p.listenMode === "original"} onBypass={original => setListenMode(original ? "original" : "normal")} available={!p.audioUnavailable} onClose={onClose} />
    </div>
    <TabPanel idPrefix={id} value="compare" active={comparing}>
      <AudioComparison embedded url={url} title={item.title} duration={length} channels={item.channels ?? 0}
        initialStart={p.now()} source={{ eq: p.eqSettings }} profileName={profile} onBlindChange={setBlind} onLoopChange={setLoopActive}
        onEditEq={() => change("eq")} onClose={() => change("eq")} />
    </TabPanel>
    <TabPanel idPrefix={id} value="spectrum" active={tab === "spectrum"}>
      <PlayerSpectrum key={url} item={item} url={url} playback={p} time={time} duration={duration}
        openEq={() => change("eq")} seekRef={spectrumSeek} />
    </TabPanel>
    <TabPanel idPrefix={id} value="signal" active={tab === "signal"}>
      <PlayerSignalPath item={item} key={url} />
    </TabPanel>
  </Dialog>;
}
