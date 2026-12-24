import type { Destination, ExportPlan, PlanItem, ProjectedImage } from "../api/types";
import type { MsgText, TFn } from "../i18n";

export type Policy = "skip" | "overwrite";
export const actions = ["create", "replace", "skip", "shared", "blocked", "unavailable"] as const;
export type Action = (typeof actions)[number];
export type Category = "audio" | "extras";

function action(row: { errors: MsgText[]; path: string; shared: boolean; exists: boolean }, policy: Policy): Action {
  if (row.errors.length) return "blocked";
  if (row.shared) return "shared";
  if (!row.path) return "unavailable";
  if (!row.exists) return "create";
  return policy === "skip" ? "skip" : "replace";
}

export function previewRows(plan: ExportPlan, policy: Policy, t: TFn) {
  const items = plan.items.map((i) => ({ ...i, kind: "track" as const, shared: false }));
  const aux = <K extends "cover" | "extra" | "manifest" | "playlist" | "checksum" | "lrc">(
    kind: K,
    list: {
      album_id: number;
      destination: Destination;
      path: string;
      errors: MsgText[];
      exists: boolean;
      src_rel?: string;
      shared?: boolean;
      artwork?: ProjectedImage;
    }[],
    label: string,
  ) =>
    list.map((c) => ({
      track_id: -1,
      album_id: c.album_id,
      destination: c.destination,
      src_rel: c.src_rel ?? label,
      path: c.path,
      errors: c.errors,
      warnings: [] as string[],
      exists: c.exists,
      integrity: "ok" as PlanItem["integrity"],
      forced: false,
      kind,
      shared: c.shared ?? false,
      artwork: c.artwork,
    }));
  const covers = aux("cover", plan.covers, t("tools.cover"));
  const extras = aux("extra", plan.extras ?? [], t("tools.extra"));
  const manifests = aux("manifest", plan.manifests ?? [], t("tools.manifest"));
  const playlists = aux("playlist", plan.playlists ?? [], t("tools.playlist"));
  const checksums = aux("checksum", plan.checksums ?? [], t("tools.checksum"));
  const lrcs = aux("lrc", plan.lrcs ?? [], t("tools.lrc"));
  return [...items, ...covers, ...extras, ...manifests, ...playlists, ...checksums, ...lrcs].map((row, index) => ({
    ...row,
    id: index, // Index in the full plan, before filtering or grouping.
    action: action(row, policy),
    category: row.kind === "track" ? ("audio" as const) : ("extras" as const),
  }));
}
export type PreviewRow = ReturnType<typeof previewRows>[number];

export function summarize(rows: PreviewRow[]) {
  const groups = new Map<Destination, Record<Category, Partial<Record<Action, number>>>>();
  let errors = 0;
  let existing = 0;
  let existingAudio = 0;
  for (const row of rows) {
    let group = groups.get(row.destination);
    if (!group) {
      group = { audio: {}, extras: {} };
      groups.set(row.destination, group);
    }
    const counts = group[row.category];
    counts[row.action] = (counts[row.action] ?? 0) + 1;
    if (row.errors.length) errors++;
    if (row.exists && !row.shared) {
      existing++;
      if (row.category === "audio") existingAudio++;
    }
  }
  return { groups, errors, existing, existingAudio };
}

export interface PreviewSelection {
  destination: Destination;
  category: Category;
  action: Action;
}

export function previewAction(row: PreviewRow, t: TFn) {
  const keys = {
    create: "preview.newFile", replace: "preview.replaceFile", skip: "preview.skipFile",
    shared: "export.shared", blocked: "preview.blockedFile", unavailable: "preview.unavailable",
  } as const;
  const label = t(keys[row.action]);
  return row.category === "extras" && (row.action === "create" || row.action === "replace")
    ? `${label} · ${t("preview.pendingExtra")}` : label;
}

export function matchesPreview(row: PreviewRow, destination: Destination | "all", category: Category | "all",
  action: Action | "all", filter: "all" | "errors" | "existing", needle: string) {
  return (destination === "all" || row.destination === destination) &&
    (category === "all" || row.category === category) &&
    (action === "all" || row.action === action) &&
    (filter === "all" || (filter === "errors" ? row.errors.length > 0 : row.exists && !row.shared)) &&
    (!needle || row.path.toLowerCase().includes(needle) || row.src_rel.toLowerCase().includes(needle));
}
