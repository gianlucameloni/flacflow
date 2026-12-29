import { AlertTriangle, X } from "lucide-react";
import { type MsgText, useT } from "../i18n";
import { splitTechnical } from "../pages/planErrors";

/** A plan message; the technical part (raw flac text) goes into <details>. */
export function PlanMessage({ msg, tone }: { msg: MsgText; tone: "error" | "warn" }) {
  const t = useT();
  const { summary, detail } = tone === "error" ? splitTechnical(msg) : { summary: t.msg(msg), detail: null };
  const Icon = tone === "error" ? X : AlertTriangle;
  return (
    <div className={`font-sans ${tone === "error" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}`}>
      <div className="flex items-start gap-1">
        <Icon size={12} aria-hidden className="mt-0.5 shrink-0" /> <span>{summary}</span>
      </div>
      {detail && (
        <details className="ml-4 text-zinc-600 dark:text-zinc-400">
          <summary className="cursor-pointer text-xs">{t("export.technicalDetail")}</summary>
          <code className="break-all text-xs">{detail}</code>
        </details>
      )}
    </div>
  );
}
