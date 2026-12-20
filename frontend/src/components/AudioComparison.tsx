import { Pause, Play } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  ABX_TRIALS, type ComparisonAudio, type MatchMode, drawTrials, loadComparison, MAX_PASSAGE_SECONDS,
  MIN_PASSAGE_SECONDS, passageLimit, type Reference,
} from "../audio/comparePlayback";
import { fmtNumber, useT } from "../i18n";
import { usePlayer } from "./Player";
import { Button } from "./ui/Button";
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
};

const tenth = (seconds: number) => Math.floor(seconds * 10) / 10;
const referenceStyle = "aria-pressed:border-indigo-500 aria-pressed:bg-indigo-100 dark:aria-pressed:bg-indigo-950";

export function AudioComparison({ url, title, duration, channels, initialStart = 0, source, onClose }: Props) {
  const t = useT();
  const { sampleRate, holdForComparison, volume } = usePlayer();
  const eq = "eq" in source;
  const [mode, setMode] = useState<MatchMode>(eq && channels <= 2 ? "lufs" : "rms");
  const [rate, setRate] = useState(sampleRate ?? 48_000);
  const maxLength = Math.min(tenth(duration), passageLimit(channels, rate, eq));
  const [length, setLength] = useState(String(Math.min(maxLength, 6)));
  const [start, setStart] = useState(String(tenth(Math.min(initialStart, Math.max(0, duration - Number(length))))));
  const valid = start !== "" && Number(start) >= 0 && length !== "" && Number(length) >= MIN_PASSAGE_SECONDS
    && Number(length) <= maxLength && Number(start) + Number(length) <= duration + 0.000001;
  const [selected, setSelected] = useState<Side>("A");
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [info, setInfo] = useState<Pick<ComparisonAudio, "matched" | "codec" | "mode"> | null>(null);
  const [error, setError] = useState("");
  const [test, setTest] = useState<Test | null>(null);
  const [heardX, setHeardX] = useState(false);
  const runningTest = test && test.answered < ABX_TRIALS;
  const ctx = useRef<AudioContext | null>(null);
  const prepared = useRef<ComparisonAudio | null>(null);
  const pending = useRef<AbortController | null>(null);
  const release = useRef<(() => void) | null>(null);

  function releasePlayer() {
    release.current?.();
    release.current = null;
  }

  function interrupt() {
    pending.current?.abort();
    pending.current = null;
    prepared.current?.loop.pause();
    setPlaying(false);
    setLoading(false);
    release.current = null;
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

  function interruptRequest() {
    pending.current?.abort();
    pending.current = null;
    setLoading(false);
  }

  async function prepare(event: FormEvent) {
    event.preventDefault();
    if (!valid || loading) return;
    clearPassage();
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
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
      const audio = await loadComparison(context, url, Number(start), Number(length), volume, source, controller.signal, mode);
      if (controller.signal.aborted) return;
      prepared.current = audio;
      setInfo({ mode: audio.mode, matched: audio.matched, codec: audio.codec });
      audio.loop.start(0);
      setPlaying(true);
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(reason instanceof ComparisonError ? reason.message : t("comparison.failed"));
      }
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setLoading(false);
        if (!prepared.current) releasePlayer();
      }
    }
  }

  function reference(side: Side): Reference {
    return side === "X" ? test?.trials[test.answered] ?? 0 : side === "A" ? 0 : 1;
  }

  function select(side: Side) {
    prepared.current?.loop.select(reference(side));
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
    audio.loop.start(reference(selected));
    setPlaying(true);
    if (selected === "X") setHeardX(true);
  }

  function startTest() {
    select("A");
    setHeardX(false);
    setTest({ trials: drawTrials(), answered: 0, correct: 0 });
  }

  function answer(guess: Reference) {
    if (!runningTest || !heardX) return;
    select("A");
    setHeardX(false);
    setTest({ ...test, answered: test.answered + 1, correct: test.correct + Number(test.trials[test.answered] === guess) });
  }

  return <Dialog open className={eq ? "max-w-2xl!" : ""} title={t(eq ? "comparison.eq" : "comparison.export")} subtitle={title} testId="audio-comparison"
    onClose={close} footer={<Button onClick={close}>{t("common.close")}</Button>}>
    <form className="space-y-2" onSubmit={(event) => void prepare(event)}>
      <div className={eq ? "grid items-end gap-2 sm:grid-cols-[1fr_1fr_auto_auto]" : "flex flex-wrap items-end gap-2"}>
        <label className="grid gap-1 text-sm">{t("comparison.start")}
          <input type="number" className={eq ? "input min-w-0" : "input w-32"} min={0} step="any" value={start} disabled={!!runningTest}
            onChange={(e) => { clearPassage(); setStart(e.target.value); }} />
        </label>
        <label className="grid gap-1 text-sm">{t("comparison.length")}
          <input type="number" className={eq ? "input min-w-0" : "input w-32"} min={MIN_PASSAGE_SECONDS} max={MAX_PASSAGE_SECONDS} step="any"
            value={length} disabled={!!runningTest} onChange={(e) => { clearPassage(); setLength(e.target.value); }} />
        </label>
        {eq && <label className="grid gap-1 text-sm">{t("comparison.matchMode")}
          <select className="select h-[34px] py-0" value={mode} disabled={!!runningTest || loading}
            onChange={e => { clearPassage(); setMode(e.target.value as MatchMode); }}>
            <option value="lufs" disabled={channels > 2}>{t("comparison.unitLufs")}</option>
            <option value="rms">{t("comparison.unitRms")}</option>
            <option value="off">{t("player.modeOff")}</option>
          </select>
        </label>}
        {loading ? <Button onClick={() => { clearPassage(); releasePlayer(); }}>{t("comparison.cancel")}</Button>
          : <Button type="submit" variant={info ? "secondary" : "primary"} disabled={!valid || !!runningTest || !!info}>{t("comparison.prepare")}</Button>}
      </div>
      {!valid && <p className="text-sm text-amber-700 dark:text-amber-300">{t("comparison.range", { max: fmtNumber(maxLength, 1) })}</p>}
    </form>
    {loading && <p role="status" className="text-sm">{t("comparison.loading")}</p>}
    {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p>}
    {info && <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("comparison.listen")}>
        <Button icon={playing ? Pause : Play} onClick={toggle}>{t(playing ? "comparison.pause" : "comparison.play")}</Button>
        <Button className={referenceStyle} aria-pressed={selected === "A"} onClick={() => select("A")}>{t("comparison.a")}</Button>
        <Button className={referenceStyle} aria-pressed={selected === "B"} onClick={() => select("B")}>
          {t(eq ? "comparison.bEq" : "comparison.bEncoded", { codec: info.codec ?? "" })}
        </Button>
        {runningTest && <Button className={referenceStyle} aria-pressed={selected === "X"} onClick={() => select("X")}>X</Button>}
      </div>
      <p className="text-xs text-zinc-600 dark:text-zinc-400">{t(info.mode === "off" ? "comparison.raw" : !info.matched ? "comparison.unmatched" : info.mode === "lufs" ? "comparison.lufs" : "comparison.matched")}</p>
      <div className="space-y-2 border-t border-zinc-200 pt-3 dark:border-zinc-700">
        {runningTest ? <>
          <p role="status" className="text-sm">{t("comparison.trial", { trial: test.answered + 1, total: ABX_TRIALS })}</p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={!heardX} onClick={() => answer(0)}>{t("comparison.isA")}</Button>
            <Button disabled={!heardX} onClick={() => answer(1)}>{t("comparison.isB")}</Button>
            <Button variant="ghost" onClick={() => { select("A"); setTest(null); setHeardX(false); }}>{t("comparison.endTest")}</Button>
          </div>
        </> : <>
          {test && <p role="status" className="text-sm font-semibold">{t("comparison.score", { correct: test.correct, total: ABX_TRIALS })}</p>}
          <Button onClick={startTest}>{t("comparison.startTest", { n: ABX_TRIALS })}</Button>
          <p className="mt-2 text-xs text-zinc-600 dark:text-zinc-400">{t("comparison.testHelp")}</p>
        </>}
      </div>
    </div>}
  </Dialog>;
}

export class ComparisonError extends Error {}
