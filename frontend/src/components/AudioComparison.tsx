import {chancePercent} from "../audio/abx";
import {PRESETS,presetNames} from "../audio/builtinPresets";
import {useEqPresets,type SavedPreset} from "../hooks/useEqPresets";
import { Pause, Play, Square } from "lucide-react";
import { type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ABX_TRIALS, type ComparisonAudio, type MatchMode, drawTrials, loadComparison, MAX_PASSAGE_SECONDS,
  MIN_PASSAGE_SECONDS, passageLimit, type Reference,
} from "../audio/comparePlayback";
import { fmtNumber, useT } from "../i18n";
import { usePlayer } from "./Player";
import { Button } from "./ui/Button";
import { Progress } from "./ui/Progress";
import { Dialog } from "./ui/Dialog";

type Side = "A" | "B" | "X";
type Test = { trials: Reference[]; answered: number; correct: number };
type Props = {
  url: string;
  title: string;
  duration: number;
  channels: number;
  initialStart?: number;
  source: Parameters<typeof loadComparison>[5];
  onClose: () => void;
  embedded?: boolean;
  profileName?: string;
  tracks?: [string, string];
  onEditEq?: () => void;
  /** The player tab keeps the main transport available until the listener starts a loop. */
  onLoopChange?: (active: boolean) => void;
  onBlindChange?: (active: boolean) => void;
};

const tenth = (seconds: number) => Math.floor(seconds * 10) / 10;
function LoopProgress({ loop, playing }: { loop: ComparisonAudio["loop"]; playing: boolean }) {
  const t = useT();
  const [position, setPosition] = useState(loop.position);
  useLayoutEffect(() => {
    const update = () => setPosition(loop.position());
    update();
    if (!playing) return;
    const timer = window.setInterval(update, 50);
    return () => window.clearInterval(timer);
  }, [loop, playing]);

  return <Progress size="sm" label={t("comparison.position")} done={position} total={loop.duration}
    detail={fmtNumber(position, 1) + " / " + fmtNumber(loop.duration, 1) + " s"}
    className="[&_[role=progressbar]>div]:transition-none" />;
}

function sameEq(a:Pick<SavedPreset,"bands"|"preampDb">,b:Pick<SavedPreset,"bands"|"preampDb">){
  return a.preampDb===b.preampDb && a.bands.length===b.bands.length && a.bands.every((band,i)=>{
    const other=b.bands[i]!;
    return band.type===other.type && band.gain===other.gain && band.frequency===other.frequency && band.q===other.q;
  });
}

function ReferenceSelect({choose,reference}:{choose:(preset:SavedPreset|null)=>void; reference:SavedPreset|null}){
  const t=useT();
  const names=presetNames(t);
  const {presets}=useEqPresets();
  const choices=[...Object.entries(PRESETS).map(([id,preset])=>({...preset,name:names[id as keyof typeof names]})),...presets];
  // Keep the selected snapshot if a shared preset changes during this comparison.
  let index=reference?choices.findIndex(p=>p.name===reference.name && sameEq(p,reference)):-1;
  if(reference && index===-1) index=choices.push(reference)-1;
  return <label className="flex flex-wrap items-center gap-2">{t("comparison.reference")}
    <select className="select w-auto max-w-full" value={index} onChange={e=>choose(choices[+e.target.value]??null)}>
      <option value={-1}>{t("spectrumSignal.original")}</option>
      {choices.map((p,i)=><option key={i} value={i}>{p.name}</option>)}
    </select>
  </label>
}

export function AudioComparison({ url, title, duration, channels, initialStart = 0, source, onClose, embedded = false, tracks, profileName, onEditEq, onBlindChange, onLoopChange }: Props) {
  const t = useT();
  const { sampleRate, holdForComparison, volume, now, setEqSettings, setListenMode } = usePlayer();
  const manual = !!onLoopChange;
  const eq = "eq" in source;
  const [mode, setMode] = useState<MatchMode>(eq && channels <= 2 ? "lufs" : "rms");
  const [rate, setRate] = useState(sampleRate ?? 48_000);
  const maxLength = Math.min(tenth(duration), passageLimit(channels, rate, eq));
  const clampStart = (at: number) => tenth(Math.max(0, Math.min(at, duration - MIN_PASSAGE_SECONDS)));
  const defaultLength = Math.min(maxLength, embedded ? MAX_PASSAGE_SECONDS : 6);
  const remainingAt = (at: number) => tenth(duration - at + 0.000001);
  const [start, setStart] = useState(() => String(manual ? clampStart(initialStart)
    : tenth(Math.min(initialStart, Math.max(0, duration - defaultLength)))));
  const [length, setLength] = useState(() => String(manual ? Math.min(defaultLength, remainingAt(Number(start))) : defaultLength));
  const valid = start !== "" && Number(start) >= 0 && length !== "" && Number(length) >= MIN_PASSAGE_SECONDS
    && Number(length) <= maxLength && Number(start) + Number(length) <= duration + 0.000001;
  const [selected, setSelected] = useState<Side>("A");
  const [playing, setPlaying] = useState(false);
  const [preparing, setPreparing] = useState<"play" | "pause" | null>(null);
  const loading = preparing !== null;
  const [info, setInfo] = useState<ComparisonAudio | null>(null);
  const [error, setError] = useState("");
  const [reference,choose]=useState<SavedPreset|null>(null);
  const [count,setCount]=useState(ABX_TRIALS);
  const [test, setTest] = useState<Test | null>(null);
  const [heardX, setHeardX] = useState(false);
  const runningTest = test && test.answered < test.trials.length;
  const section = useRef<HTMLElement>(null);
  const blind = !!runningTest;
  const active = loading || !!info;
  useLayoutEffect(() => {
    if (!active || !onLoopChange) return;
    onLoopChange(true);
    return () => onLoopChange(false);
  }, [active, onLoopChange]);
  useLayoutEffect(() => {
    if (!blind || !onBlindChange) return;
    onBlindChange(true);
    return () => onBlindChange(false);
  }, [blind, onBlindChange]);
  const ctx = useRef<AudioContext | null>(null);
  const prepared = useRef<ComparisonAudio | null>(null);
  const pending = useRef<AbortController | null>(null);
  const release = useRef<(() => void) | null>(null);

  function releasePlayer() {
    release.current?.();
    release.current = null;
  }

  function interrupt() {
    release.current = null;
    if (manual) return clearPassage();
    interruptRequest();
    prepared.current?.loop.pause();
    setPlaying(false);
  }

  function holdPlayer() {
    release.current ??= holdForComparison(interrupt);
  }

  function dispose() {
    pending.current?.abort();
    pending.current = null;
    prepared.current?.loop.pause();
    prepared.current = null;
    const context = ctx.current;
    ctx.current = null;
    if (context) void context.close().catch(() => undefined);
    releasePlayer();
  }

  function close() {
    dispose();
    onClose();
  }

  // A new track must never start a second comparison as a side effect of queue navigation.
  const entryUrl = useRef(url);
  const settings = eq ? JSON.stringify(source.eq) : "";
  useEffect(() => {
    if (!embedded) return;
    if (url !== entryUrl.current) {
      close();
      return;
    }
    section.current?.focus({ preventScroll: true });
    if (manual) stopLoop();
    else if (valid) void prepare();
    return interruptRequest;
  }, [embedded, url, settings]);

  useEffect(() => dispose, []);

  function clearPassage() {
    interruptRequest();
    prepared.current?.loop.pause();
    prepared.current = null;
    setInfo(null);
    setPlaying(false);
    setTest(null);
    setHeardX(false);
    setSelected("A");
    setError("");
  }

  function editPassage() {
    clearPassage();
    if (manual) releasePlayer();
  }

  function stopLoop() {
    clearPassage();
    releasePlayer();
  }

  function capturePosition() {
    const at = clampStart(now());
    setStart(String(at));
    if (Number(length) > remainingAt(at)) setLength(String(remainingAt(at)));
  }

  function interruptRequest() {
    pending.current?.abort();
    pending.current = null;
    setPreparing(null);
  }

  async function prepare(at = Number(start), match = mode) {
    if (!valid || runningTest) return;
    clearPassage();
    const controller = new AbortController();
    pending.current = controller;
    const play = !manual || (loading ? preparing === "play" : !info || playing);
    setPreparing(play ? "play" : "pause");
    holdPlayer();
    try {
      const context = ctx.current ?? new AudioContext(rate === 48_000 && sampleRate == null ? undefined : { sampleRate: rate });
      ctx.current = context;
      setRate(context.sampleRate);
      if (context.sampleRate < 8000 || context.sampleRate > 192_000 ||
          Number(length) > passageLimit(channels, context.sampleRate, eq)) {
        setError(t("comparison.range", { max: fmtNumber(Math.min(maxLength, passageLimit(channels, context.sampleRate, eq)), 1) }));
        return;
      }
      await context.resume();
      if (controller.signal.aborted) return;
      const audio = await loadComparison(context, url, at, Number(length), volume, eq && reference ? {...source,reference:{...reference,enabled:true}}:source, controller.signal, match);
      if (controller.signal.aborted) return;
      if (play) audio.loop.start(0);
      prepared.current = audio;
      setInfo(audio);
      setPlaying(play);
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(reason instanceof ComparisonError ? reason.message : t("comparison.failed"));
      }
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setPreparing(null);
        if (!prepared.current) releasePlayer();
      }
    }
  }

  function sideIndex(side: Side): Reference {
    return side === "X" ? test?.trials[test.answered] ?? 0 : side === "A" ? 0 : 1;
  }

  function select(side: Side) {
    prepared.current?.loop.select(sideIndex(side));
    setSelected(side);
    if (side === "X" && playing) setHeardX(true);
  }

  function toggle() {
    const audio = prepared.current;
    if (!audio) return;
    if (playing) {
      audio.loop.pause();
      setPlaying(false);
      return;
    }
    holdPlayer();
    audio.loop.start(sideIndex(selected));
    setPlaying(true);
    if (selected === "X") setHeardX(true);
  }

  function move(direction: -1 | 1) {
    if (!valid || runningTest) return;
    const at = Math.max(0, Math.min(Number(start) + direction * Number(length), tenth(duration - Number(length))));
    if (at === Number(start)) return;
    section.current?.focus({ preventScroll: true });
    setStart(String(at));
    if (!manual || active) void prepare(at);
  }

  function endTest() {
    select("A");
    setTest(null);
    setHeardX(false);
    section.current?.focus({ preventScroll: true });
  }

  function shortcut(event: KeyboardEvent<HTMLElement>) {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.nativeEvent.isComposing) return;
    if (event.target instanceof HTMLElement && event.target.closest("input, select, textarea, [contenteditable]")) return;
    const key = event.key.toLowerCase();
    if (!["a", "b", "x", " ", "arrowleft", "arrowright", "escape"].includes(key)) return;
    if (key === " " && event.target instanceof HTMLButtonElement) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat) return;
    if (key === "escape") return runningTest ? endTest() : close();
    if (key === "arrowleft" || key === "arrowright") return move(key === "arrowleft" ? -1 : 1);
    if (!info) return;
    if (key === " ") toggle();
    if (key === "a" || key === "b" || (key === "x" && runningTest)) select(key.toUpperCase() as Side);
  }

  function startTest() {
    section.current?.closest("[data-dialog-body]")?.scrollTo(0, 0);
    section.current?.focus({ preventScroll: true });
    select("A");
    setHeardX(false);
    setTest({ trials: drawTrials(count), answered: 0, correct: 0 });
  }

  function answer(guess: Reference) {
    if (!runningTest || !heardX) return;
    section.current?.focus({ preventScroll: true });
    select("A");
    setHeardX(false);
    setTest({ ...test, answered: test.answered + 1, correct: test.correct + Number(test.trials[test.answered] === guess) });
  }

  const labels = {
    A: tracks ? "A · " + tracks[0] : reference ? (blind ? "A" : "A · "+reference.name) : t("comparison.a"),
    B: tracks ? "B · " + tracks[1] : eq ? t("comparison.bEq") + (!blind && profileName ? " · " + profileName : "")
      : t("comparison.bEncoded", { codec: info?.codec ?? "" }),
    X: "X",
  };
  const listening = info && <div className="space-y-2" role="group" aria-label={t("comparison.listen")}>
    <div className="flex flex-wrap items-center gap-2">
      <Button icon={playing ? Pause : Play} onClick={toggle}>{t(playing ? "comparison.pause" : "comparison.play")}</Button>
      {manual && <Button icon={Square} onClick={() => { stopLoop(); section.current?.focus(); }}>{t("comparison.stop")}</Button>}
      {(["A", "B", "X"] as const).map(side => (side !== "X" || blind) &&
        <Button key={side} variant={selected === side ? "primary" : "secondary"}
          className="max-w-full whitespace-normal! wrap-anywhere font-semibold!"
          aria-pressed={selected === side} onClick={() => select(side)}>{labels[side]}</Button>)}
    </div>
    <p aria-live="polite" aria-atomic="true" className="text-sm font-medium wrap-anywhere">
      {t(playing ? "comparison.playing" : "comparison.paused", { side: labels[selected] })}
    </p>
    <LoopProgress loop={info.loop} playing={playing} />
  </div>;

  const trials = info && <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
    {runningTest ? <>
      <p role="status" className="text-sm">{t("comparison.trial", { trial: test.answered + 1, total: test.trials.length })}</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={!heardX} onClick={() => answer(0)}>{t("comparison.isA")}</Button>
        <Button disabled={!heardX} onClick={() => answer(1)}>{t("comparison.isB")}</Button>
        <Button variant="ghost" onClick={endTest}>{t("comparison.endTest")}</Button>
      </div>
    </> : <>
      {test && <p role="status" className="text-sm font-semibold">{t("comparison.score", { correct: test.correct, total: test.trials.length })}</p>}
      {test && <p className="text-xs">{t("comparison.chance",{p:fmtNumber(chancePercent(test.correct,test.trials.length),4)})}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm">{t("comparison.count")} <select className="select w-auto" value={count} onChange={e=>setCount(+e.target.value)}>
          {[10,16,20].map(n=><option key={n}>{n}</option>)}
        </select></label>
        <Button onClick={startTest}>{t("comparison.startTest", { n: count })}</Button>
      </div>
      <p className="mt-2 text-xs text-zinc-600 dark:text-zinc-400">{t("comparison.testHelp")}</p>
    </>}
  </div>;

  const setup = manual && !active;
  const body = <>
    {setup && eq && <div className="space-y-2 text-sm wrap-anywhere">
      <div className="flex flex-wrap gap-x-6 gap-y-1 font-medium">
        <span>{labels.A}</span><span>{labels.B}</span>
      </div>
      <ReferenceSelect choose={choose} reference={reference}/>
      {reference && <p>{t(sameEq(reference,source.eq)?"comparison.same":"comparison.fixed")}</p>}
      {!source.eq.enabled && <div className="flex flex-wrap items-center gap-2">
        <span>{t("comparison.preview")}</span>
        <Button size="sm" onClick={() => {
          setListenMode("normal");
          setEqSettings({ ...source.eq, enabled: true });
        }}>{t("player.enableEq")}</Button>
      </div>}
      {!reference && source.eq.preampDb === 0 && source.eq.bands.every(band => band.gain === 0) &&
        <p className="text-sm font-medium">{t("comparison.flat")}</p>}
    </div>}
    {embedded && listening}
    {embedded && trials}
    {embedded && !blind && <div className="flex flex-wrap items-center gap-2">
      {setup && <Button onClick={capturePosition}>{t("comparison.current")}</Button>}
      <Button disabled={!valid || Number(start) <= 0} onClick={() => move(-1)}>{t("comparison.previous")}</Button>
      <Button disabled={!valid || Number(start) >= tenth(duration - Number(length))} onClick={() => move(1)}>{t("comparison.next")}</Button>
      {onEditEq && <Button onClick={onEditEq}>{t("comparison.edit")}</Button>}
    </div>}
    <form className="space-y-2" onSubmit={event => {
      event.preventDefault();
      if (loading || info) return;
      if (manual) {
        section.current?.focus({ preventScroll: true });
        section.current?.closest("[data-dialog-body]")?.scrollTo(0, 0);
      }
      void prepare();
    }}>
      <div className={eq ? "grid grid-cols-2 items-end gap-2 md:grid-cols-[1fr_1fr_auto_auto]" : "flex flex-wrap items-end gap-2"}>
        <label className="grid min-w-0 wrap-anywhere gap-1 text-sm">{t("comparison.start")}
          <input type="number" className={eq ? "input min-w-0" : "input w-32"} min={0} step="any" value={start} disabled={!!runningTest}
            onChange={(e) => { editPassage(); setStart(e.target.value); }} />
        </label>
        <label className="grid min-w-0 wrap-anywhere gap-1 text-sm">{t("comparison.length")}
          <input type="number" className={eq ? "input min-w-0" : "input w-32"} min={MIN_PASSAGE_SECONDS} max={MAX_PASSAGE_SECONDS} step="any"
            value={length} disabled={!!runningTest} onChange={(e) => { editPassage(); setLength(e.target.value); }} />
        </label>
        {eq && <label className="grid min-w-0 wrap-anywhere gap-1 text-sm">{t("comparison.matchMode")}
          <select className="select min-w-0" value={mode} disabled={!!runningTest || loading}
            onChange={e => {
              const value = e.target.value as MatchMode;
              clearPassage();
              setMode(value);
              if (embedded && valid && (!manual || info)) void prepare(Number(start), value);
              else if (manual) releasePlayer();
            }}>
            <option value="lufs" disabled={channels > 2}>{t("comparison.unitLufs")}</option>
            <option value="rms">{t("comparison.unitRms")}</option>
            <option value="off">{t("player.modeOff")}</option>
          </select>
        </label>}
        {loading ? <Button onClick={stopLoop}>{t("comparison.cancel")}</Button>
          : (!manual || !info) && <Button type="submit" icon={manual ? Play : undefined} className="whitespace-normal" variant={info ? "secondary" : "primary"} disabled={!valid || !!runningTest || !!info}>
            {t(manual || tracks ? "comparison.startLoop" : "comparison.prepare")}
          </Button>}
      </div>
      {!valid && <p className="text-sm text-amber-700 dark:text-amber-300">{t("comparison.range", { max: fmtNumber(maxLength, 1) })}</p>}
    </form>
    {loading && <p role="status" className="text-sm">{t("comparison.loading")}</p>}
    {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p>}
    {info && <div className="space-y-3">
      {!embedded && listening}
      {embedded && !blind && <div className="space-y-1 text-sm" data-testid="comparison-levels">
        <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("comparison.levels")}</p>
        {info.levels.map(({ lufs, rmsDb, adjustment, gainDb }, i) => {
          const rms = info.mode === "rms" || channels > 2;
          const before = rms ? rmsDb : lufs;
          const unit = rms ? t("comparison.rmsDb") : t("comparison.unitLufs");
          return <div key={i} className="grid gap-x-3 rounded-panel bg-(--surface-raised) p-2 tabular-nums sm:grid-cols-2">
          <span className="min-w-0 wrap-anywhere">{i === 0 ? labels.A : profileName ? `B · ${profileName}` : t("comparison.bEq")}</span>
          <span>{before === null ? "—" : fmtNumber(before,1)} {unit}</span>
          <span>{t("comparison.adjust")} {fmtNumber(adjustment,1)} dB</span>
          <span>{t("comparison.result")} {before === null ? "—" : "≈ " + fmtNumber(before + gainDb,1)} {unit}</span>
        </div>})}
        <p>{t("comparison.protection")} {fmtNumber(info.protection,1)} dB</p>
        <p className="text-xs">{t("comparison.loopGain")}</p>
      </div>}
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t(info.mode === "off" ? "comparison.raw" : !info.matched ? "comparison.unmatched" : info.mode === "lufs" ? "comparison.lufs" : "comparison.matched")}</p>
      {!embedded && trials}
    </div>}
  </>;

  if (embedded) return <section ref={section} tabIndex={-1} data-dialog-focus aria-label={t("comparison.eq")} data-testid="audio-comparison"
    className="min-w-0 space-y-3" onKeyDown={shortcut}>
    {body}
    {info && <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("comparison.keys")}</p>}
  </section>;

  return <Dialog open className={eq ? "max-w-2xl!" : ""} title={t(tracks ? "align.listen" : eq ? "comparison.eq" : "comparison.export")} subtitle={title} testId="audio-comparison"
    onClose={close} footer={<Button onClick={close}>{t("common.close")}</Button>}>
    {body}
  </Dialog>;
}

export class ComparisonError extends Error {}
