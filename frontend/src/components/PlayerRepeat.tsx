import { X } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import type { RepeatError } from "../audio/useAbRepeat";
import { useT } from "../i18n";
import { formatDuration } from "../lib";
import { Button } from "./ui/Button";

function markerTime(time: number): string {
  const tenths = Math.round(time * 10);
  return `${formatDuration(Math.floor(tenths / 10))}.${tenths % 10}`;
}

export function PlayerRepeat({ start, end, onMarkStart, onMarkEnd, onStart, onClear, onClose }: {
  start: number | null;
  end: number | null;
  onMarkStart: () => RepeatError | undefined;
  onMarkEnd: () => RepeatError | undefined;
  onStart: () => void;
  onClear: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  const [error, setError] = useState<RepeatError>();
  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, []);

  return (
    <section
      id="player-repeat" aria-labelledby="player-repeat-title" data-testid="player-repeat"
      className="absolute inset-x-2 bottom-full mb-2 rounded-(--radius-panel) border border-zinc-200 bg-white p-3 shadow-xl sm:right-4 sm:left-auto sm:w-88 dark:border-zinc-700 dark:bg-zinc-900"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          onClose();
        }
      }}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 id="player-repeat-title" tabIndex={-1} ref={heading} className="text-sm font-semibold">{t("player.repeatTitle")}</h2>
        <Button size="sm" variant="ghost" icon={X} iconOnly label={t("common.close")} onClick={onClose} />
      </div>
      <div className="mt-2 grid grid-cols-2 gap-2 text-sm">
        <div className="space-y-1">
          <div className="tabular-nums" data-testid="repeat-start">
            {start === null ? t("player.repeatStartEmpty") : t("player.repeatStartAt", { time: markerTime(start) })}
          </div>
          <Button size="sm" onClick={() => setError(onMarkStart())}>{t("player.repeatSetStart")}</Button>
        </div>
        <div className="space-y-1">
          <div className="tabular-nums" data-testid="repeat-end">
            {end === null ? t("player.repeatEndEmpty") : t("player.repeatEndAt", { time: markerTime(end) })}
          </div>
          <Button size="sm" onClick={() => setError(onMarkEnd())} disabled={start === null}>{t("player.repeatSetEnd")}</Button>
        </div>
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">
        {error === "not-ready" ? t("player.repeatNotReady") : t("player.repeatTooShort")}
      </p>}
      <div className="mt-3 flex justify-end gap-2">
        <Button size="sm" disabled={start === null} onClick={() => { onClear(); setError(undefined); }}>
          {t("player.repeatClear")}
        </Button>
        <Button variant="primary" size="sm" disabled={end === null} onClick={onStart}>{t("player.repeatEnable")}</Button>
      </div>
    </section>
  );
}
