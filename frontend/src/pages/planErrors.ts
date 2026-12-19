import type { AlbumSummary, Destination, ExportPlan, PlanItem } from "../api/types";
import { msgCode, msgParamOf, msgText, translate, type MsgText } from "../i18n";
import { albumTitle, flacSummary } from "../lib";

export type CauseKind = "missing-tag" | "corrupt" | "empty-name" | "empty-segment" | "collision" | "edition-suffix" | "source" | "other";

export interface ErrorGroup {
  key: string;
  albumId: number;
  albumName: string;
  kind: CauseKind;
  /** one-line title, e.g. «6 tracce senza TRACKNUMBER» */
  title: string;
  /** probable cause and the way out */
  cause: string;
  affected: { item: PlanItem; values: string[] }[];
  destinations: Destination[];
  /** the raw messages the group was built from (first few) */
  messages: MsgText[];
  hasCover: boolean;
  /** corrupt tracks that can be forced */
  forceable: number[];
}

interface Classified {
  kind: CauseKind;
  key: string;
  /** noun phrase for N tracks */
  phrase: (n: number) => string;
}

/** Template variable -> the tag the user has to fill in. */
const VAR_TAG: Record<string, string> = { track: "TRACKNUMBER", disc: "DISCNUMBER", year: "DATE", tracktotal: "TRACKTOTAL", disctotal: "DISCTOTAL" };
const tagOf = (v: string) => v.split("|").map((x) => VAR_TAG[x.trim().toLowerCase()] ?? x.trim().toUpperCase()).join(" / ");

const lowerFirst = (s: string) => `${s.charAt(0).toLowerCase()}${s.slice(1)}`;
const paramText = (m: MsgText, name: string) => String(msgParamOf(m, name) ?? "");

/** Groups a plan message by its code (never by its wording): `plan.*` codes come from backend/flacflow/i18n. */
export function classify(msg: MsgText): Classified {
  switch (msgCode(msg)) {
    case "plan.missing_tag": {
      const v = paramText(msg, "var");
      return { kind: "missing-tag", key: `missing:${v}`, phrase: (n) => translate("planErr.missingTag", { n, tag: tagOf(v) }) };
    }
    case "plan.source_corrupt":
      return { kind: "corrupt", key: "corrupt", phrase: (n) => translate("common.corruptTracksN", { n }) };
    case "plan.empty_after_sanitize": {
      const v = paramText(msg, "var");
      return { kind: "empty-name", key: `empty:${v}`, phrase: (n) => translate("planErr.emptyName", { n, name: `{${v}}` }) };
    }
    case "plan.empty_segment": {
      const vars = paramText(msg, "vars");
      return { kind: "empty-segment", key: `seg:${vars}`, phrase: (n) => translate("planErr.emptySegment", { n, vars }) };
    }
    case "plan.same_dest":
    case "plan.same_dest_more":
      return { kind: "collision", key: "collision", phrase: (n) => translate("planErr.collision", { n }) };
    case "plan.edition_template":
    case "plan.edition_missing":
    case "plan.edition_segment":
    case "plan.edition_inconsistent":
    case "plan.edition_too_long":
      return { kind: "edition-suffix", key: msgCode(msg), phrase: () => msgText(msg) };
    case "plan.source_changed":
    case "plan.source_missing":
      return { kind: "source", key: `src:${msgCode(msg)}`, phrase: (n) => `${translate("count.track", { n })}: ${lowerFirst(msgText(msg))}` };
    default:
      return { kind: "other", key: `other:${JSON.stringify(msg)}`, phrase: (n) => `${msgText(msg)}${n > 1 ? ` (${translate("count.track", { n })})` : ""}` };
  }
}

function probableCause(kind: CauseKind, album: AlbumSummary | undefined): string {
  switch (kind) {
    case "missing-tag":
      if (!album) return translate("planErr.causeTagEmpty");
      if (album.provider_id === null) return translate("planErr.causeNoProvider");
      if (album.modified_tracks === 0) return translate("planErr.causeRulesNotApplied", { name: album.provider_name ?? translate("planErr.providerWord") });
      return translate("planErr.causeStillEmpty");
    case "corrupt":
      return translate("planErr.causeCorrupt");
    case "empty-name":
      return translate("planErr.causeEmptyName");
    case "empty-segment":
      return translate("planErr.causeEmptySegment");
    case "collision":
      return translate("planErr.causeCollision");
    case "source":
      return translate("planErr.causeSource");
    default:
      return "";
  }
}

/** Blocking errors of a plan grouped by album and probable cause («Night Signals: 6 tracce senza TRACKNUMBER»). */
export function groupPlanErrors(plan: ExportPlan, albums: AlbumSummary[]): ErrorGroup[] {
  const byAlbum = new Map(albums.map((a) => [a.id, a]));
  const groups = new Map<string, ErrorGroup & { tracks: Map<number, ErrorGroup["affected"][number]>; dests: Set<Destination> }>();
  const add = (albumId: number, msg: MsgText, item: PlanItem | null, dest: Destination, forceable: boolean) => {
    const c = classify(msg);
    const key = `${albumId}|${c.key}`;
    let g = groups.get(key);
    if (!g) {
      const album = byAlbum.get(albumId);
      g = {
        key,
        albumId,
        albumName: album ? albumTitle(album) : (plan.albums[String(albumId)] ?? translate("common.album")),
        kind: c.kind,
        title: "",
        cause: probableCause(c.kind, album),
        affected: [],
        destinations: [],
        messages: [],
        hasCover: false,
        forceable: [],
        tracks: new Map(),
        dests: new Set(),
      };
      groups.set(key, g);
    }
    if (!item) g.hasCover = true;
    else {
      const trackId = item.track_id;
      let track = g.tracks.get(trackId);
      if (!track) {
        track = { item, values: [] };
        g.tracks.set(trackId, track);
      }
      if (c.kind === "empty-name") {
        const value = paramText(msg, "value");
        const detail = tagOf(paramText(msg, "var")) + " → " + value;
        if (value && !track.values.includes(detail)) track.values.push(detail);
      }
      if (forceable) g.forceable.push(trackId);
    }
    g.dests.add(dest);
    if (g.messages.length < 3 && !g.messages.some((x) => JSON.stringify(x) === JSON.stringify(msg))) g.messages.push(msg);
    (g as { phraseFn?: (n: number) => string }).phraseFn = c.phrase;
  };
  for (const it of plan.items)
    for (const e of it.errors) add(it.album_id, e, it, it.destination, msgCode(e) === "plan.source_corrupt" && it.integrity === "corrupt");
  for (const c of plan.covers) for (const e of c.errors) add(c.album_id, e, null, c.destination, false);
  for (const c of [...(plan.extras ?? []), ...(plan.manifests ?? []), ...(plan.checksums ?? [])]) for (const e of c.errors) add(c.album_id, e, null, c.destination, false);
  const out: ErrorGroup[] = [];
  for (const g of groups.values()) {
    const fn = (g as unknown as { phraseFn: (n: number) => string }).phraseFn;
    const n = g.tracks.size;
    g.affected = [...g.tracks.values()];
    g.destinations = (["flac", "mp3", "opus", "flac_lite"] as Destination[]).filter((d) => g.dests.has(d));
    g.forceable = [...new Set(g.forceable)];
    g.title = n > 0 ? fn(n) : msgText(g.messages[0]);
    const { tracks: _t, dests: _d, ...rest } = g;
    void _t;
    void _d;
    out.push(rest);
  }
  const order: CauseKind[] = ["corrupt", "missing-tag", "empty-segment", "empty-name", "collision", "edition-suffix", "source", "other"];
  return out.sort((a, b) => a.albumName.localeCompare(b.albumName) || order.indexOf(a.kind) - order.indexOf(b.kind));
}

/** A plan message as a short line plus the technical text (the raw `flac -t` output of a corrupt source). */
export function splitTechnical(msg: MsgText): { summary: string; detail: string | null } {
  if (msgCode(msg) !== "plan.source_corrupt") return { summary: msgText(msg), detail: null };
  const raw = msgText(msgParamOf(msg, "detail") as MsgText);
  const sum = flacSummary(raw);
  return { summary: `${translate("planErr.corruptSource")}${sum && sum !== raw ? `: ${sum}` : ""} (${translate("planErr.canForce")})`, detail: sum && sum !== raw ? raw : sum === raw && raw ? raw : null };
}
