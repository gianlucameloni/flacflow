import type { ReactNode } from "react";
import { destLabel, type Destination, type ExportPlan } from "../api/types";
import { type MsgText, useT } from "../i18n";
import { type PreviewLine, previewAction, type PreviewRow, rowState, type RowState } from "./exportPreviewModel";
import { PlanMessage } from "./PlanMessage";
import { TRACK_TAGS_DRAWER_ID } from "./TrackTagsDrawer";
import { Badge, type Tone } from "./ui/Badge";

export interface LineTools {
  plan: ExportPlan;
  /** false while a newer preview is on its way: tags belong to the current plan only */
  tagsAvailable: boolean;
  listen: (row: PreviewRow) => ReactNode;
  onTags: (row: PreviewRow, opener: HTMLButtonElement) => void;
  isOpen: (row: PreviewRow) => boolean;
  onForce: (trackId: number, on: boolean) => void;
  /** whether the row itself matches the filters, or only accompanies one that does */
  matches: (row: PreviewRow) => boolean;
}

const TONE: Partial<Record<RowState, Tone>> = { replace: "warn", blocked: "error", unavailable: "error" };

export function OutputStatus({ row, tools }: { row: PreviewRow; tools: LineTools }) {
  const t = useT();
  const text = previewAction(row, tools.plan.ok, t);
  const state = rowState(row, tools.plan.ok);
  // New files are the usual case: plain text keeps the exceptions easy to spot.
  const badge = state === "create" ? <span className="px-2 text-xs font-medium text-(--success)">{text}</span>
    : <Badge tone={TONE[state]} className={row.kind === "track" ? undefined : "whitespace-normal"}
        title={row.shared ? t("export.anotherDestinationAlready") : undefined}>{text}</Badge>;
  if (row.kind !== "track") return badge;
  const open = tools.isOpen(row);
  return (
    <button
      type="button"
      className="rounded-badge aria-expanded:outline-2 aria-expanded:outline-(--modified) enabled:hover:brightness-95"
      data-testid="plan-destination-tags"
      data-tags={`${row.track_id}:${row.destination}`}
      title={t("export.showDestinationTags")}
      aria-label={`${text} · ${t("export.showDestinationTagsFor", { path: row.path || row.src_rel, destination: destLabel(row.destination, tools.plan.labels) })}`}
      aria-expanded={open}
      aria-controls={open ? TRACK_TAGS_DRAWER_ID : undefined}
      disabled={!tools.tagsAvailable}
      onClick={(e) => tools.onTags(row, e.currentTarget)}
    >
      {badge}
    </button>
  );
}

/** Errors and warnings of a line. A message shared by all its formats appears once. */
export function LineMessages({ rows, plan }: { rows: PreviewRow[]; plan: ExportPlan }) {
  const t = useT();
  const found = new Map<string, { msg: MsgText; tone: "error" | "warn"; dests: Destination[] }>();
  for (const row of rows) {
    for (const [tone, list] of [["error", row.errors], ["warn", row.warnings]] as const) {
      for (const msg of list) {
        const key = tone + JSON.stringify(msg);
        const entry = found.get(key) ?? { msg, tone, dests: [] };
        if (!entry.dests.includes(row.destination)) entry.dests.push(row.destination);
        found.set(key, entry);
      }
    }
  }
  if (!found.size) return null;
  return (
    <div className="export-messages text-xs">
      {[...found].map(([key, { msg, tone, dests }]) => (
        <div key={key} className="flex items-baseline gap-1.5">
          {dests.length < rows.length && <strong>{t("preview.messageFor", { destinations: dests.map(d => destLabel(d, plan.labels)).join(", ") })}</strong>}
          <PlanMessage msg={msg} tone={tone} />
        </div>
      ))}
    </div>
  );
}

export function ForceToggle({ line, onForce }: { line: PreviewLine; onForce: LineTools["onForce"] }) {
  const t = useT();
  const row = Object.values(line.cells).find(r => r.kind === "track" && (r.integrity === "corrupt" || r.forced));
  if (!row) return null;
  return (
    <label
      className="inline-flex cursor-pointer items-center gap-1 rounded-chip border border-red-300 bg-white px-1.5 py-0.5 text-xs text-red-700 dark:border-red-800 dark:bg-zinc-900 dark:text-red-400"
      title={t("export.exportThisCorrupt")}
    >
      <input type="checkbox" data-testid="force-toggle" checked={row.forced} onChange={(e) => onForce(row.track_id, e.target.checked)} />
      {t("export.force2")}
    </label>
  );
}
