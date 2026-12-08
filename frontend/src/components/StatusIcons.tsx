import { AlertTriangle, Check, CircleAlert, CircleHelp, Loader2, Minus, X } from "lucide-react";
import type { ReactElement } from "react";

const P = { size: 14, "aria-hidden": true, className: "shrink-0" } as const;

/** Integrity status icon: never colour-only (the label / tooltip always accompanies it). */
export function IntegrityIcon({ status }: { status: string }): ReactElement {
  switch (status) {
    case "ok":
      return <Check {...P} className="shrink-0 text-green-700 dark:text-green-400" />;
    case "corrupt":
      return <X {...P} strokeWidth={3} className="shrink-0 text-red-700 dark:text-red-400" />;
    case "error":
      return <CircleAlert {...P} className="shrink-0 text-red-700 dark:text-red-400" />;
    case "unverifiable":
      return <CircleHelp {...P} className="shrink-0 text-amber-700 dark:text-amber-400" />;
    case "running":
      return <Loader2 {...P} className="shrink-0 animate-spin text-sky-700 dark:text-sky-400" />;
    default:
      return <Minus {...P} className="shrink-0 text-zinc-500 dark:text-zinc-400" />;
  }
}

/** Spectral verdict icon (same tone as VERDICT_TONE). */
export function VerdictIcon({ verdict }: { verdict: string }): ReactElement {
  if (verdict === "hires_ok" || verdict === "cd_ok") return <Check {...P} className="shrink-0 text-green-700 dark:text-green-400" />;
  // not the glyph of "not analysed" (a dash): an inconclusive analysis ran and could not tell
  if (verdict === "inconclusive") return <CircleHelp {...P} className="shrink-0 text-zinc-500 dark:text-zinc-400" />;
  return <AlertTriangle {...P} className="shrink-0 text-amber-700 dark:text-amber-400" />;
}
