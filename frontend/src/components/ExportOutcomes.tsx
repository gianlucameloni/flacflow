import { AlertTriangle, Check } from "lucide-react";
import type { ExportRun } from "../api/types";
import { labelMap, useT } from "../i18n";

const HOOK_STATUS = labelMap("hookStatus");

/** One post-export outcome (MD5, ReplayGain, media server, hook) as a row of the run card: same layout for all of them. */
function OutcomeRow({ ok, label, children, detail, testId }: { ok: boolean; label: string; children: React.ReactNode; detail?: React.ReactNode; testId: string }) {
  const Icon = ok ? Check : AlertTriangle;
  return (
    <li className="grid grid-cols-[1rem_8rem_minmax(0,1fr)] items-start gap-x-2 py-1.5 text-sm" data-testid={testId} data-ok={ok ? "1" : "0"}>
      <Icon size={14} aria-hidden className={`mt-0.5 ${ok ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"}`} />
      <span className="truncate font-medium" title={label}>{label}</span>
      <div className={`min-w-0 ${ok ? "text-zinc-700 dark:text-zinc-300" : "text-amber-800 dark:text-amber-300"}`}>
        {children}
        {detail}
      </div>
    </li>
  );
}

export function RunOutcomes({ r }: { r: ExportRun }) {
  const t = useT();
  const g = (v: number | null) => (v === null ? "—" : `${v.toFixed(2)} dB`);
  const rg = r.replaygain && r.replaygain.albums.length > 0 ? r.replaygain : null;
  const servers = r.media_servers?.servers ?? [];
  const hooks = r.hooks?.hooks ?? [];
  const md5 = r.md5_filled ?? 0;
  if (!rg && servers.length === 0 && hooks.length === 0 && md5 === 0) return null;
  return (
    <div data-testid="run-outcomes">
      <div className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("export.afterOutcomes")}</div>
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
        {md5 > 0 && (
          <OutcomeRow ok label="MD5" testId="run-md5-filled">
            {t("export.md5Filled", { n: md5 })}
          </OutcomeRow>
        )}
        {rg && (
          <OutcomeRow
            ok={rg.warnings.length === 0}
            label="ReplayGain"
            testId="run-replaygain"
            detail={
              <details className="text-xs">
                <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("status.details")}</summary>
                <ul className="space-y-0.5">
                  {rg.albums.map((a) => (
                    <li key={a.album_id}>
                      <span className="font-medium">{a.name}</span> — {t("export.rgTracks", { n: a.tracks, min: g(a.track_gain_min), max: g(a.track_gain_max) })}
                      {a.mode === "album" && `, ${t("export.rgAlbum", { gain: g(a.album_gain) })}${a.album_peak !== null ? ` (${t("export.rgPeak", { peak: a.album_peak.toFixed(6) })})` : ""}`}
                    </li>
                  ))}
                </ul>
                {rg.warnings.map((w, i) => (
                  <p key={i} data-testid="replaygain-warnings" className="text-amber-700 dark:text-amber-400">{t.msg(w)}</p>
                ))}
              </details>
            }
          >
            {t("export.rgAlbumsN", { n: rg.albums.length })}
            {rg.warnings.length > 0 && ` — ${t.msg(rg.warnings[0]!)}`}
          </OutcomeRow>
        )}
        {servers.map((s) => (
          <OutcomeRow key={`ms${s.id}`} ok={s.ok} label={s.name} testId="run-media-server">
            {s.ok ? t.msg(s.message) || t("export.scanRequested") : `${t("export.scanFailed")} — ${t.msg(s.message)}`}
          </OutcomeRow>
        ))}
        {hooks.map((h) => (
          <OutcomeRow
            key={`h${h.script}`}
            ok={h.status === "ok"}
            label={h.script}
            testId="run-hook"
            detail={
              h.output.trim() !== "" && (
                <details className="mt-1 text-xs">
                  <summary className="cursor-pointer text-zinc-600 dark:text-zinc-400">{t("hooks.outputTail")}</summary>
                  <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-chip bg-zinc-100 p-2 font-mono text-caption text-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">{h.output}</pre>
                </details>
              )
            }
          >
            {HOOK_STATUS[h.status]}
            {h.exit_code !== null && ` · ${t("hooks.exitCode", { code: h.exit_code })}`} · {t("hooks.seconds", { s: h.duration })}
            {h.message && h.status !== "ok" && ` — ${t.msg(h.message)}`}
          </OutcomeRow>
        ))}
      </ul>
    </div>
  );
}
