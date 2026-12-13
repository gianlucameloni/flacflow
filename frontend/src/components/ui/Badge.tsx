import type { HTMLAttributes, ReactNode } from "react";

export type Tone = "neutral" | "ok" | "warn" | "error" | "info" | "accent";

const TONE: Record<Tone, string> = {
  neutral: "",
  ok: "badge-ok",
  warn: "badge-warn",
  error: "badge-error",
  info: "badge-info",
  accent: "badge-accent",
};

/** Status badge. Use the neutral tone for formats, existing files and zero counts. */
export function Badge({ tone = "neutral", className = "", children, ...rest }: { tone?: Tone; children?: ReactNode } & HTMLAttributes<HTMLSpanElement>) {
  return (
    <span className={`badge ${TONE[tone]} ${className}`.trim()} {...rest}>
      {children}
    </span>
  );
}
