import type { SourceAlbum, SourceStandaloneItem } from "../api/types";

export type CatalogGroupBy = "artist" | "store" | "none";
export type CatalogSortBy = "artist" | "date" | "modified" | "album" | "quality" | "tracks" | "size";
export type CatalogSortDir = "asc" | "desc";
export type CatalogStatusFilter = "active" | "attention" | "held" | "all";
export type CatalogFormatFilter = "all" | "lossless" | "hires" | "lossy";

export interface CatalogFilters {
  search: string;
  status: CatalogStatusFilter;
  format: CatalogFormatFilter;
  genre: string[];
}

export interface AlbumGroup {
  key: string;
  label: string;
  sortKey: string;
  albums: SourceAlbum[];
  trackCount: number;
  totalSize: number;
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

function cmpText(a: string, b: string): number {
  return collator.compare(a, b);
}

function cmpNullableNum(a: number | null, b: number | null, dir: CatalogSortDir): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1; // missing values always last
  if (b === null) return -1;
  return dir === "asc" ? a - b : b - a;
}

export function matchesStatus(state: string, filter: CatalogStatusFilter): boolean {
  if (filter === "all") return true;
  if (filter === "active") return state === "inbox" || state === "attention";
  if (filter === "attention") return state === "attention";
  return state === "deferred" || state === "ignored" || state === "processed";
}

type CatalogItem = SourceAlbum | SourceStandaloneItem;

export const artistInitials = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0–9", "#", "other", "unknown"];

export function artistInitial(item: CatalogItem): string {
  const name = ("artist_sort" in item && item.artist_sort.trim()) || item.artist.trim();
  if (!name) return "unknown";
  const first = Array.from(name.normalize("NFD"))[0]!;
  if (/^[A-Za-z]$/.test(first)) return first.toUpperCase();
  if (/\p{N}/u.test(first)) return "0–9";
  return /\p{L}/u.test(first) ? "other" : "#";
}

export interface CatalogDetails {
  store: string[];
  year: string[];
  codec: string[];
  initials: string[];
}

// Match the folder grouping for standalone files as well as albums.
function storeOf(item: CatalogItem): string {
  return ("store" in item ? item.store : item.parent_rel.split("/")[0] ?? "").trim();
}

export function catalogOptions(albums: SourceAlbum[], standalone: SourceStandaloneItem[]) {
  const items = [...albums, ...standalone];
  return {
    stores: [...new Set(items.map(storeOf))].sort(cmpText),
    years: [...new Set(items.map(item => item.year))].sort((a, b) => cmpNullableNum(a, b, "desc")),
    codecs: [...new Set(albums.map(a => a.codec).filter(Boolean))].sort(cmpText),
  };
}

export function matchesDetails(item: CatalogItem, filters: Omit<CatalogDetails, "initials">): boolean {
  if (filters.store.length && !filters.store.includes(storeOf(item) || "/")) return false;
  if (filters.year.length && !filters.year.includes(String(item.year ?? "unknown"))) return false;
  return !filters.codec.length || ("codec" in item && filters.codec.includes(item.codec));
}

export function filterInitials<T extends CatalogItem>(items: T[], initials: string[]): T[] {
  return initials.length ? items.filter(item => initials.includes(artistInitial(item))) : items;
}

export function filterCatalogAlbums(albums: SourceAlbum[], filters: CatalogFilters): SourceAlbum[] {
  const q = filters.search.trim().toLowerCase();
  const genres = new Set(filters.genre.map(g => g.toLowerCase()));
  return albums.filter((a) => {
    if (!matchesStatus(a.state, filters.status)) return false;
    if (filters.format === "lossless" && a.source_kind !== "lossless") return false;
    if (filters.format === "hires" && !a.hi_res) return false;
    if (filters.format === "lossy" && a.source_kind !== "lossy") return false;
    if (genres.size && !a.genres.some(g => genres.has(g.toLowerCase()))) return false;
    if (q) {
      const hay = `${a.artist} ${a.album} ${a.path} ${a.date} ${a.format_label} ${a.genres.join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function filterStandaloneItems(
  items: SourceStandaloneItem[],
  search: string,
  status: CatalogStatusFilter,
): SourceStandaloneItem[] {
  const q = search.trim().toLowerCase();
  return items.filter((it) => {
    if (!matchesStatus(it.state, status)) return false;
    if (q) {
      const hay = `${it.name} ${it.artist} ${it.album} ${it.path} ${it.kind}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function compareAlbums(a: SourceAlbum, b: SourceAlbum, sortBy: CatalogSortBy, dir: CatalogSortDir): number {
  const mult = dir === "asc" ? 1 : -1;
  let primary = 0;
  switch (sortBy) {
    case "artist": {
      const ak = a.artist_sort || a.artist;
      const bk = b.artist_sort || b.artist;
      if (!ak && !bk) primary = 0;
      else if (!ak) return 1;
      else if (!bk) return -1;
      else primary = cmpText(ak, bk) * mult;
      if (primary === 0) primary = cmpNullableNum(a.year, b.year, "asc");
      break;
    }
    case "date":
      primary = cmpNullableNum(a.year, b.year, dir);
      if (primary === 0 && a.date !== b.date) {
        if (!a.date) return 1;
        if (!b.date) return -1;
        primary = cmpText(a.date, b.date) * mult;
      }
      break;
    case "modified":
      primary = (a.mtime_ns - b.mtime_ns) * mult;
      break;
    case "album":
      primary = cmpText(a.album, b.album) * mult;
      break;
    case "quality":
      primary = (a.format_rank - b.format_rank) * mult;
      break;
    case "tracks":
      primary = (a.track_count - b.track_count) * mult;
      break;
    case "size":
      primary = (a.size - b.size) * mult;
      break;
  }
  if (primary !== 0) return primary;
  const byTitle = cmpText(a.album, b.album);
  if (byTitle !== 0) return byTitle;
  return cmpText(a.path, b.path);
}

export function groupCatalogAlbums(
  albums: SourceAlbum[],
  groupBy: CatalogGroupBy,
  sortBy: CatalogSortBy,
  dir: CatalogSortDir,
  labels: { unknownArtist: string; rootFolder: string },
): AlbumGroup[] {
  if (groupBy === "none") {
    const sorted = [...albums].sort((a, b) => compareAlbums(a, b, sortBy, dir));
    return sorted.length
      ? [
          {
            key: "__all__",
            label: "",
            sortKey: "",
            albums: sorted,
            trackCount: sorted.reduce((acc, a) => acc + a.track_count, 0),
            totalSize: sorted.reduce((acc, a) => acc + a.size, 0),
          },
        ]
      : [];
  }

  const map = new Map<string, AlbumGroup>();
  for (const a of albums) {
    let key: string;
    let label: string;
    let sortKey: string;
    if (groupBy === "artist") {
      const clean = a.artist.trim();
      key = clean ? `artist:${clean.toLowerCase()}` : "artist:__unknown__";
      label = clean || labels.unknownArtist;
      sortKey = clean ? (a.artist_sort.trim() || clean) : "";
    } else {
      const store = a.store.trim();
      key = store ? `store:${store.toLowerCase()}` : "store:__root__";
      label = store || labels.rootFolder;
      sortKey = store;
    }
    let group = map.get(key);
    if (!group) {
      group = { key, label, sortKey, albums: [], trackCount: 0, totalSize: 0 };
      map.set(key, group);
    }
    group.albums.push(a);
    group.trackCount += a.track_count;
    group.totalSize += a.size;
  }

  const groups = [...map.values()];
  // Sort albums inside each group: when sorting by artist, order an artist's discography by year asc
  const innerSort: CatalogSortBy = groupBy === "artist" && sortBy === "artist" ? "date" : sortBy;
  const innerDir: CatalogSortDir = groupBy === "artist" && sortBy === "artist" ? "asc" : dir;
  for (const g of groups) {
    g.albums.sort((a, b) => compareAlbums(a, b, innerSort, innerDir));
  }

  const mult = dir === "asc" ? 1 : -1;
  const groupYear = (g: AlbumGroup): number | null => {
    const years = g.albums.map((a) => a.year).filter((y): y is number => y !== null);
    if (!years.length) return null;
    return dir === "asc" ? Math.min(...years) : Math.max(...years);
  };
  const groupMtime = (g: AlbumGroup): number => Math.max(...g.albums.map((a) => a.mtime_ns), 0);
  const groupQuality = (g: AlbumGroup): number => Math.max(...g.albums.map((a) => a.format_rank), 0);

  groups.sort((a, b) => {
    if (sortBy === "modified") {
      const diff = (groupMtime(a) - groupMtime(b)) * mult;
      if (diff !== 0) return diff;
    } else if (sortBy === "date") {
      const diff = cmpNullableNum(groupYear(a), groupYear(b), dir);
      if (diff !== 0) return diff;
    } else if (sortBy === "quality") {
      const diff = (groupQuality(a) - groupQuality(b)) * mult;
      if (diff !== 0) return diff;
    } else if (sortBy === "tracks") {
      const diff = (a.trackCount - b.trackCount) * mult;
      if (diff !== 0) return diff;
    } else if (sortBy === "size") {
      const diff = (a.totalSize - b.totalSize) * mult;
      if (diff !== 0) return diff;
    }
    // Missing/unknown group always goes last
    if (!a.sortKey && !b.sortKey) return 0;
    if (!a.sortKey) return 1;
    if (!b.sortKey) return -1;
    return cmpText(a.sortKey, b.sortKey) * (sortBy === "artist" ? mult : 1);
  });
  return groups;
}

export function isDescendantOf(path: string, ancestor: string): boolean {
  if (ancestor === "") return path !== "";
  return path.startsWith(`${ancestor}/`);
}

function* ancestors(path: string) {
  while (path) {
    const slash = path.lastIndexOf("/");
    path = slash < 0 ? "" : path.slice(0, slash);
    yield path;
  }
}

function coveredByParent(path: string, selected: Set<string>): boolean {
  for (const parent of ancestors(path)) if (selected.has(parent)) return true;
  return false;
}

export function pruneSelectedFolders(paths: string[]): string[] {
  const unique = new Set(paths);
  if (unique.has("")) return [""];
  return [...unique].filter(path => !coveredByParent(path, unique)).sort((a, b) => {
    const depth = a.split("/").length - b.split("/").length;
    return depth || cmpText(a, b);
  });
}

export type FolderSelectionState = "selected" | "covered" | "indeterminate" | "none";

// Index once per selection change. Each row then only needs to check its own ancestors.
export function indexSelection(paths: string[]) {
  const selected = new Set(paths);
  const inside = new Map<string, number>();
  for (const path of selected) {
    for (const parent of ancestors(path)) inside.set(parent, (inside.get(parent) ?? 0) + 1);
  }
  function state(path: string): FolderSelectionState {
    if (selected.has(path)) return "selected";
    if (coveredByParent(path, selected)) return "covered";
    return inside.has(path) ? "indeterminate" : "none";
  }
  function summary(targets: string[]) {
    let count = 0;
    let covered = 0;
    let partial = false;
    for (const path of targets) {
      const current = state(path);
      if (current === "covered") covered++;
      if (current === "selected" || current === "covered") count++;
      if (current === "indeterminate") partial = true;
    }
    const checked = count > 0 && count === targets.length;
    return { checked, count, indeterminate: !checked && (count > 0 || partial), locked: covered === targets.length };
  }
  return { paths, state, summary, countInside: (path: string) => inside.get(path) ?? 0 };
}

export type FolderSelection = ReturnType<typeof indexSelection>;

export function toggleFilteredFolders(selection: FolderSelection, targets: string[]): string[] {
  if (!selection.summary(targets).checked) return pruneSelectedFolders([...selection.paths, ...targets]);
  // Never remove a parent selected in Filesystem to uncheck one of its children.
  const remove = new Set(targets);
  return selection.paths.filter(path => !remove.has(path));
}

export function toggleFolderInSelection(selectedFolders: string[], path: string): string[] {
  if (selectedFolders.includes(path)) {
    return selectedFolders.filter((p) => p !== path);
  }
  // Selecting a parent replaces any children already selected inside it
  const withoutChildren = selectedFolders.filter((p) => !isDescendantOf(p, path));
  return pruneSelectedFolders([...withoutChildren, path]);
}
