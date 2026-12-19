import type { CSSProperties } from "react";
import { useT } from "../i18n";

interface Props {
  time: number;
  duration: number;
  onSeek: (seconds: number) => void;
  className: string;
  step?: number;
  testId?: string;
}

export function PlayerSeek({ time, duration, onSeek, className, step = 0.1, testId }: Props) {
  const t = useT();
  const max = duration || 1;
  const value = Math.max(0, Math.min(time, max));
  return (
    <input
      type="range"
      min={0}
      max={max}
      step={step}
      value={value}
      onChange={(event) => onSeek(Number(event.target.value))}
      className={`ff-seek flex-1 ${className}`}
      style={{ "--played": `${100 * value / max}%` } as CSSProperties}
      aria-label={t("player.seek")}
      data-testid={testId}
    />
  );
}
