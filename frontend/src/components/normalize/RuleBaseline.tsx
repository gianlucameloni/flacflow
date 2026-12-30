import { Link } from "@tanstack/react-router";
import { AlertTriangle } from "lucide-react";
import { useId, useMemo, useState } from "react";
import type { RuleMode, RulePreview } from "../../api/normalization";
import type { AlbumDiff } from "../../api/types";
import { useT } from "../../i18n";
import { DiffTable } from "../DiffTable";

interface Props {
  preview: RulePreview;
  includeRules: RuleMode;
  onChange: (include: RuleMode) => void;
  disabled?: boolean;
}

const kinds = ["added", "changed", "removed"] as const;
const identifier = /^(?:BARCODE|EAN|UPC|CATALOGNUMBER|ISRC|MUSICBRAINZ_.*ID|DISCOGS_.*ID)$/i;

function summarize(album: AlbumDiff) {
  const keys = { added: new Set<string>(), changed: new Set<string>(), removed: new Set<string>() };
  const lost = new Set<string>();
  let pictures = 0;
  const totals = new Set<string>();
  for (const track of album.tracks) {
    for (const tag of track.tags) {
      keys[tag.kind].add(tag.key);
      if (/^(TRACKTOTAL|DISCTOTAL)$/i.test(tag.key)) totals.add(tag.key);
      if (tag.kind === "removed" && identifier.test(tag.key)) lost.add(tag.key);
    }
    if (track.pictures) pictures++;
  }
  return { keys, lost, pictures, totals };
}

/** A controlled, draft-only choice. The parent owns both the effective metadata and draft persistence. */
export function RuleBaseline({ preview, includeRules, onChange, disabled }: Props) {
  const t = useT();
  const hint = useId();
  const { plan, provider } = preview;
  const profile = [
    provider.name,
    provider.use_common && t("be.label.pipeline_common"),
  ].filter(Boolean).join(" + ");
  if (!plan.tracks.length) return null;
  return (
    <section className="space-y-4 [overflow-wrap:anywhere]" data-testid="norm-rule-baseline">
      <div className="norm-card space-y-3" data-active={!!includeRules}>
        <label className="flex cursor-pointer items-start gap-3">
          <input
            type="checkbox"
            className="mt-1 h-4 w-4 shrink-0 accent-indigo-600"
            data-testid="norm-include-rules"
            aria-describedby={hint}
            checked={!!includeRules}
            onChange={event => onChange(event.target.checked)}
            disabled={disabled}
          />
          <span>
            <strong className="block text-base">{t("norm.includeRules")}</strong>
            <span className="text-sm">{profile}{provider.source !== "none" && " · " + t(`pipeDiff.${provider.source}`)}</span>
          </span>
        </label>
        {includeRules && provider.source === "suggested" && (
          <p className="text-sm">{plan.suggestion_reason && t.msg(plan.suggestion_reason)} {t("norm.noAssignment")}</p>
        )}
        <p id={hint} role="status">{t(includeRules ? "norm.withRules" : "norm.withoutRules")}</p>
      </div>
      {includeRules && preview.retained && preview.risks && Object.keys(preview.risks).length > 0 && (
        <div className="space-y-2 rounded-panel border p-3 text-sm" data-testid="norm-rule-risk">
          <strong className="flex items-center gap-2">
            {includeRules !== "keep" && <AlertTriangle size={18} />}
            {t(includeRules === "keep" ? "norm.kept" : "norm.retentionRisk")}
          </strong>
          {(["publication", "recording", "stores", "names"] as const).map(group =>
            preview.risks?.[group]?.length ? <p key={group}>
              {t(`keep.${group}`)} · <code>{preview.risks[group]?.join(", ")}</code>
            </p> : null)}
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={includeRules === "keep"} disabled={disabled}
              onChange={event => onChange(event.target.checked ? "keep" : true)} />
            {t("norm.retain")}
          </label>
          <Link className="link" to="/settings" search={{ tab: "albums", section: "tags" }}
            target="_blank" rel="noopener noreferrer">{t("norm.manageSchema")}</Link>
        </div>
      )}
      {includeRules && <RuleChanges plan={includeRules === "keep" && preview.retained ? preview.retained.plan : plan}
        grouped={!!preview.retained} />}
    </section>
  );
}

function RuleChanges({ plan, grouped }: { plan: AlbumDiff; grouped: boolean }) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const { keys, lost, pictures, totals } = useMemo(() => summarize(plan), [plan]);
  return (
    <>
      <div className="space-y-2">
        <h3>{t("guide.preview")} · {t("workspace.tracksToChange", { n: plan.tracks.length, total: plan.track_count })}</h3>
        <dl className="divide-y divide-zinc-500/20 text-sm">
          {kinds.map(kind => keys[kind].size > 0 && (
            <div key={kind} className="grid gap-1 py-2 sm:grid-cols-[10rem_1fr]">
              <dt className={kind === "removed" ? "font-medium text-red-800 dark:text-red-300" : "font-medium"}>
                {t(`pipeDiff.filter.${kind}`)} · {keys[kind].size}
              </dt>
              <dd className="max-h-24 overflow-auto font-mono text-xs leading-5">{[...keys[kind]].join(", ")}</dd>
            </div>
          ))}
        </dl>
        {pictures > 0 && <p>{t("pipeDiff.images", { n: pictures })}</p>}
        {!grouped && !!lost.size && (
          <p className="flex gap-2 rounded-panel bg-amber-50 p-3 text-amber-950 dark:bg-amber-950/60 dark:text-amber-200" data-testid="norm-rule-risk">
            <AlertTriangle size={18} className="mt-0.5 shrink-0" aria-hidden />
            <span>{t("norm.searchRisk")} <strong>{[...lost].join(", ")}</strong></span>
          </p>
        )}
        {!!totals.size && (
          <p className="flex gap-2 rounded-panel bg-amber-50 p-3 text-amber-950 dark:bg-amber-950/60 dark:text-amber-200" data-testid="norm-rule-totals">
            <AlertTriangle size={18} className="mt-0.5 shrink-0" aria-hidden />
            <span><strong>{[...totals].join(", ")}</strong> · {t("norm.totalRisk")}</span>
          </p>
        )}
        {!!plan.warnings.length && (
          <details className="text-sm text-amber-900 dark:text-amber-200">
            <summary>{t("count.warning", { n: plan.warnings.length })}</summary>
            <ul className="mt-2 max-h-48 space-y-1 overflow-auto">
              {plan.warnings.map((warning, index) => (
                <li key={index} className={warning.tier === "block" ? "font-semibold" : ""}>
                  {warning.track_id !== null && <span>{plan.track_names[warning.track_id]} · </span>}
                  {t.msg(warning.message)}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
      <details className="space-y-3" onToggle={event => setExpanded(event.currentTarget.open)}>
        <summary className="font-medium text-indigo-800 dark:text-indigo-300" data-testid="norm-rule-details">
          {t("norm.ruleDetails")}
        </summary>
        {expanded && <DiffTable album={plan} showTrace />}
      </details>
      <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("norm.ruleUndo")}</p>
    </>
  );
}
