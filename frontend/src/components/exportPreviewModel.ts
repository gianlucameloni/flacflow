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

/** What a row shows. A blocked plan promises no writes, so it only tells which files already exist. */
export type RowState = Action | "exists" | "pending";
export const chipStates = ["blocked", "unavailable", "replace", "skip", "exists", "create", "shared"] as const;

export function rowState(row: Pick<PreviewRow, "action" | "exists">, planOk: boolean): RowState {
  if (planOk || row.action === "blocked" || row.action === "unavailable") return row.action;
  return row.exists ? "exists" : "pending";
}

export function previewAction(row: PreviewRow, planOk: boolean, t: TFn) {
  const keys = {
    create: "preview.newFile", replace: "preview.replaceFile", skip: "preview.skipFile", exists: "export.exists",
    shared: "export.shared", blocked: "preview.blockedFile", unavailable: "preview.unavailable", pending: "preview.pendingFile",
  } as const;
  const state = rowState(row, planOk);
  const label = t(keys[state]);
  return row.category === "extras" && (state === "create" || state === "replace")
    ? `${label} · ${t("preview.pendingExtra")}` : label;
}

export interface PreviewQuery {
  destination: Destination | "all";
  category: Category | "all";
  state: RowState | "all";
  needle: string;
}

export function matchesPreview(row: PreviewRow, query: PreviewQuery, planOk: boolean, albumName = "") {
  const needle = query.needle.trim().toLowerCase();
  return (query.destination === "all" || row.destination === query.destination) &&
    (query.category === "all" || row.category === query.category) &&
    (query.state === "all" || rowState(row, planOk) === query.state) &&
    (!needle || [row.path, row.src_rel, albumName].some(text => text.toLowerCase().includes(needle)));
}

/** One track or accessory file with its output for each destination. */
export interface PreviewLine {
  key: string;
  kind: PreviewRow["kind"];
  /** folder below the album folder, "" when the file sits in it */
  section: string;
  cells: Partial<Record<Destination, PreviewRow>>;
}

export interface PreviewAlbum {
  id: number;
  blocked: boolean;
  /** the folder shared by all files of the album in each destination, with a final slash */
  folders: Partial<Record<Destination, string>>;
  lines: PreviewLine[];
}

const dirOf = (path: string) => path.slice(0, path.lastIndexOf("/") + 1);
export const baseName = (path: string) => path.slice(path.lastIndexOf("/") + 1);
export const stemOf = (path: string) => path.replace(/\.[^./]+$/, "");

function commonDir(a: string, b: string) {
  const left = a.split("/");
  const right = b.split("/");
  let i = 0;
  while (i < left.length - 1 && i < right.length - 1 && left[i] === right[i]) i++;
  return left.slice(0, i).map(part => part + "/").join("");
}

/** Group the whole plan by album, before filtering, so folders stay the same while filters change. */
export function groupAlbums(rows: PreviewRow[]): PreviewAlbum[] {
  const byAlbum = new Map<number, PreviewRow[]>();
  for (const row of rows) {
    const list = byAlbum.get(row.album_id);
    if (list) list.push(row);
    else byAlbum.set(row.album_id, [row]);
  }
  const albums = [...byAlbum].map(([id, list]) => {
    const folders: PreviewAlbum["folders"] = {};
    for (const row of list) {
      if (!row.path) continue;
      const dir = dirOf(row.path);
      const known = folders[row.destination];
      folders[row.destination] = known === undefined ? dir : commonDir(known, dir);
    }
    const lines = new Map<string, PreviewLine>();
    for (const row of list) {
      const relative = row.path.slice(folders[row.destination]?.length ?? 0);
      const base = row.kind === "track" ? `track:${row.track_id}` : `${row.kind}:${relative || row.src_rel}`;
      let key = base;
      for (let i = 2; lines.get(key)?.cells[row.destination]; i++) key = `${base}:${i}`;
      const line = lines.get(key) ?? { key, kind: row.kind, section: dirOf(relative), cells: {} };
      line.cells[row.destination] = row;
      lines.set(key, line);
    }
    const all = [...lines.values()];
    return {
      id, folders, blocked: list.some(row => row.errors.length > 0),
      lines: [...all.filter(line => line.kind === "track"), ...all.filter(line => line.kind !== "track")],
    };
  });
  return [...albums.filter(album => album.blocked), ...albums.filter(album => !album.blocked)];
}

/** Keep the first lines up to the limit, cutting the last album when it goes over. */
export function limitLines(albums: PreviewAlbum[], limit: number) {
  const shown: PreviewAlbum[] = [];
  let left = limit;
  for (const album of albums) {
    if (left <= 0) break;
    shown.push(album.lines.length > left ? { ...album, lines: album.lines.slice(0, left) } : album);
    left -= album.lines.length;
  }
  return shown;
}
