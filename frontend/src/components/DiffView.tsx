import { AlertTriangle, Info, XCircle } from "lucide-react";
import type { AlbumDiff, PlanWarning, TagDiffEntry } from "../api/types";
import { DiffTable } from "./DiffTable";
import { ruleTypeLabel } from "../lib";
import { tMsg, useT } from "../i18n";

const join = (v: string[]) => v.join(" ; ");

function Entry({ e, showRemoval }: { e: TagDiffEntry; showRemoval?: boolean }) {
  const t = useT();
  const equal = JSON.stringify(e.old) === JSON.stringify(e.new);
  const respelled = e.old_key !== null && e.old_key !== e.key;
  return (
    <div className="flex flex-wrap items-center gap-x-2 font-mono text-xs">
      <span className="w-40 max-w-full font-semibold" title={respelled ? `${e.old_key} → ${e.key}` : e.key}>
        {respelled ? (
          <>
            <span className="text-red-700 line-through dark:text-red-400">{e.old_key}</span> → {e.key}
          </>
        ) : (
          e.key
        )}
      </span>
      {e.kind === "added" && (
        <span className="rounded-chip bg-green-100 px-1 text-green-800 dark:bg-green-900/40 dark:text-green-300">
          + {join(e.new)}
        </span>
      )}
      {e.kind === "removed" && (
        <>
          <span className="text-red-700 line-through dark:text-red-400">{join(e.old) || t("workspace.emptyParen")}</span>
          {showRemoval && <span className="text-zinc-500 dark:text-zinc-400">→ {t("rules.traceRemoved")}</span>}
        </>
      )}
      {e.kind === "changed" && !equal && (
        <>
          <span className="text-red-700 line-through dark:text-red-400">{join(e.old) || t("workspace.emptyParen")}</span>
          <span className="text-zinc-500 dark:text-zinc-400">→</span>
          <span className="rounded-chip bg-green-100 px-1 text-green-800 dark:bg-green-900/40 dark:text-green-300">
            {join(e.new) || t("workspace.emptyParen")}
          </span>
        </>
      )}
      {e.kind === "changed" && equal && <span className="text-zinc-500 dark:text-zinc-400">{join(e.new)}</span>}
    </div>
  );
}

export { Entry as TagDiffLine };

const SEV: Record<string, string> = {
  error: "text-red-700 dark:text-red-400",
  warning: "text-amber-700 dark:text-amber-400",
  info: "text-zinc-500 dark:text-zinc-400",
};

function Warnings({ warnings, names }: { warnings: PlanWarning[]; names: Record<string, string> }) {
  const t = useT();
  if (warnings.length === 0) return null;
  const notes = warnings.filter((w) => w.tier === "note");
  const main = warnings.filter((w) => w.tier !== "note");
  return (
    <>
      <WarningList warnings={main} names={names} />
      {notes.length > 0 && (
        <details className="mt-2 text-xs text-zinc-600 dark:text-zinc-400" data-testid="diff-notes">
          <summary className="cursor-pointer">{t("status.notes", { n: notes.length })}</summary>
          <WarningList warnings={notes} names={names} />
        </details>
      )}
    </>
  );
}

function WarningList({ warnings, names }: { warnings: PlanWarning[]; names: Record<string, string> }) {
  const t = useT();
  // group identical messages
  const groups = new Map<string, { w: PlanWarning; tracks: string[] }>();
  for (const w of warnings) {
    const key = `${w.severity}|${w.rule}|${tMsg(w.message)}`;
    const g = groups.get(key) ?? { w, tracks: [] };
    if (w.track_id !== null) g.tracks.push(names[String(w.track_id)] ?? `#${w.track_id}`);
    groups.set(key, g);
  }
  return (
    <ul className="mt-2 space-y-0.5 text-xs">
      {[...groups.values()].map(({ w, tracks }, i) => (
        <li key={i} className={`flex items-start gap-1 ${SEV[w.severity]}`}>
          {w.severity === "error" ? (
            <XCircle size={14} aria-label={t("common.error")} className="mt-0.5 shrink-0" />
          ) : w.severity === "warning" ? (
            <AlertTriangle size={14} aria-label={t("workspace.warning")} className="mt-0.5 shrink-0" />
          ) : (
            <Info size={14} aria-label={t("workspace.information")} className="mt-0.5 shrink-0" />
          )}
          <span>
            {t.msg(w.message)}
            {tracks.length > 0 && (
              <span className="text-zinc-500 dark:text-zinc-400" title={tracks.join("\n")}>
                {" "}
                — {tracks.length === 1 ? tracks[0] : t("count.track", { n: tracks.length })}
              </span>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Diff grouped by album/track (old → new, removed struck through, added highlighted) + warnings. */
export function DiffView({
  albums,
  providers,
  showTrace,
}: {
  albums: AlbumDiff[];
  showTrace?: boolean;
  /** the provider each album's pipeline runs with, changeable per album (the pipeline dialog) */
  providers?: {
    disabled?: boolean;
    list: { id: number; name: string; use_common?: boolean }[];
    onChange: (albumId: number, providerId: number | null) => void;
  };
}) {
  const t = useT();
  return (
    <div className="space-y-4">
      {albums.map((a) => (
        <section
          key={a.album_id}
          className="min-w-0 rounded-panel border border-zinc-200 [overflow-wrap:anywhere] dark:border-zinc-700"
        >
          <header className="flex flex-wrap items-center gap-2 border-b border-zinc-200 rounded-t-panel bg-indigo-50/60 px-3 py-3 dark:border-zinc-700 dark:bg-indigo-950/30">
            <h3 className="mr-auto font-semibold">{a.album_name}</h3>
            {providers ? (
              <label className="flex min-w-0 max-w-full items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-300">
                <span className="shrink-0">{t("common.provider")}</span>
                <select
                  disabled={providers.disabled}
                  className="select min-w-0 !py-0.5 text-xs"
                  value={a.provider_id ?? ""}
                  onChange={(e) => providers.onChange(a.album_id, e.target.value === "" ? null : Number(e.target.value))}
                  data-testid="pipeline-provider"
                  title={a.provider_source === "suggested" && a.suggestion_reason ? t.msg(a.suggestion_reason) : undefined}
                >
                  <option value="">{t("common.none")}</option>
                  {a.provider_id !== null && !providers.list.some((p) => p.id === a.provider_id) && (
                    <option value={a.provider_id}>{a.provider_name}</option>
                  )}
                  {providers.list.map((p) => (
                    <option key={p.id} value={p.id}>
                      {a.provider_source === "suggested" && p.id === a.provider_id
                        ? t("rules.suggestedName", { name: p.name })
                        : p.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <span className="text-xs text-zinc-500 dark:text-zinc-400">{a.provider_name ?? t("common.noProvider")}</span>
            )}
            <span className="text-xs text-zinc-500 dark:text-zinc-400">
              {t("workspace.tracksToChange", { n: a.tracks.length, total: a.track_count })}
            </span>
          </header>
          <div className="space-y-3 p-3">
            {providers && (
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-zinc-600 dark:text-zinc-300">
                <strong>
                  {[
                    a.provider_name,
                    (a.provider_id === null || providers.list.find((p) => p.id === a.provider_id)?.use_common) &&
                      t("be.label.pipeline_common"),
                  ]
                    .filter(Boolean)
                    .join(" + ")}
                </strong>
                {a.provider_source !== "none" && <span>{t(`pipeDiff.${a.provider_source}`)}</span>}
                {a.provider_source === "suggested" && a.suggestion_reason && <span>{t.msg(a.suggestion_reason)}</span>}
                {a.provider_id !== a.assigned_provider_id && (
                  <span className="font-medium text-amber-800 dark:text-amber-300">{t("pipeDiff.assign")}</span>
                )}
              </div>
            )}
            {!!a.rule_conflicts && (
              <p
                role="status"
                data-testid="pipeline-conflicts"
                className="rounded-panel border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
              >
                <strong>{t("pipeDiff.conflicts", { n: a.rule_conflicts })}</strong>
                {!!a.rule_conflict_fields?.length && (
                  <span className="ml-2 font-mono">{a.rule_conflict_fields.join(", ")}</span>
                )}
              </p>
            )}
            <DiffTable album={a} showTrace={showTrace} />
            {showTrace && a.rule_trace && <Trace album={a} />}
            <Warnings warnings={a.warnings} names={a.track_names} />
          </div>
        </section>
      ))}
    </div>
  );
}

function Trace({ album }: { album: AlbumDiff }) {
  const t = useT();
  return (
    <section className="space-y-2 border-t border-zinc-200 pt-2 dark:border-zinc-700" data-testid="pipeline-rule-trace">
      <h4 className="text-sm font-semibold">{t("rules.traceTitle")}</h4>
      {album.rule_trace?.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("rules.traceNoTagChanges")}</p>}
      <ol className="space-y-2">
        {album.rule_trace?.map((rule) => (
          <li key={rule.position} className="space-y-1">
            <h5 className="text-sm font-medium">
              {rule.position}. {ruleTypeLabel({ type: rule.rule_type, label: rule.rule_type })}
            </h5>
            {rule.tracks.map((track) => (
              <div key={track.track_id} className="border-l-2 border-zinc-200 pl-3 dark:border-zinc-700">
                <p className="text-xs text-zinc-500 dark:text-zinc-400">{album.track_names[track.track_id]}</p>
                {track.tags.map((entry) => (
                  <Entry key={entry.key} e={entry} showRemoval />
                ))}
              </div>
            ))}
          </li>
        ))}
      </ol>
    </section>
  );
}
