import type { AlbumContext, BarcodeStatus, Decision } from "../../api/normalization";
import type { IntlField, IntlTitles, OnlineFill, OnlineFillField, TrackView } from "../../api/types";
import { hasCjk, hasNonLatin } from "../../grid/intl";
import { lookup } from "../../grid/tags";
import { recommendation, toEdit } from "../intlShared";

// Mode presets can also leave artist offers unchecked. Keep the UI hint out of saved edits.
export const keptArtist = Symbol("keptArtist");

export interface PickValue {
  [keptArtist]?: boolean;
  value: string;
  checked: boolean;
  manual?: boolean;
  sourceId?: string;
  candidate?: number;
}
export interface Proposal {
  key: string;
  tag: string;
  ids: number[];
  current: string;
  value: string;
  required: boolean;
  selected: boolean;
  scope: "album" | "track" | "artist";
  disc?: number;
  online?: OnlineFillField;
  replace?: boolean;
  intl?: IntlField;
  consensus?: boolean;
  fromTitle?: boolean;
  alias?: string;
  editableAlias?: boolean;
  safe?: boolean;
  conflict?: boolean;
  barcodeStatus?: BarcodeStatus;
  present?: string[];
  original?: string;
}
export type Choices = Record<string, PickValue>;
const idOf = (tag: string, ids: number[], replace = false) => [tag, replace ? "replace" : "fill", ...ids].join(":");

export function selection(p: Proposal, choices: Choices): PickValue {
  const prior = choices[p.key];
  if (prior && (prior.manual || prior.sourceId === sourceOf(p))) return prior;
  // Drafts from before international preselection include the old default in their source ID.
  if (prior && p.intl && p.selected && prior.sourceId === sourceOf({ ...p, selected: false })) {
    return { ...prior, sourceId: sourceOf(p) };
  }
  return {
    checked: !prior && p.selected,
    value: p.value,
    sourceId: sourceOf(p),
    candidate: p.intl && recommendation(p.intl) ? (p.intl.recommended ?? undefined) : undefined,
  };
}
export function sourceOf(p: Proposal) {
  return JSON.stringify([
    p.alias ?? p.online?.release,
    p.online?.source,
    p.value,
    p.online?.name_class ?? p.safe,
    p.selected,
    p.intl?.candidates.map((c) => [c.release, c.value, c.source, c.kind, c.market, c.track_ref]),
  ]);
}

export function selectable(p: Proposal, pick: PickValue) {
  return p.ids.length > 0 && !!pick.value.trim() && pick.value.trim() !== p.current;
}

// An opt-out belongs to the proposal the user saw, not a later edition.
export function unreviewedField(p: Proposal, choices: Choices) {
  const pick = selection(p, choices);
  return !pick.checked && !pick.manual && selectable(p, pick) && choices[p.key]?.sourceId !== pick.sourceId;
}

export function optionalOffers(rows: Proposal[], choices: Choices) {
  return rows.filter((p) => p.safe && !p.required && !choices[p.key]);
}

// Only reduce calendar-valid dates. In particular, never make 2023-02-29 look valid by slicing it.
export function plainDate(value: string, precision: string): string | undefined {
  const match = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/.exec(value.trim());
  if (!match || match[1] === "0000" || (precision === "full" && match[2] && !match[3])) return;
  const full = match[1] + "-" + (match[2] ?? "01") + "-" + (match[3] ?? "01");
  const parsed = new Date(full + "T00:00:00Z");
  if (Number.isNaN(parsed.getTime()) || !parsed.toISOString().startsWith(full)) return;
  return precision === "year" ? match[1] : match[0];
}

function commonValue(tag: string, value: string, precision: string) {
  switch (tag) {
    case "DATE":
      return plainDate(value, precision);
    case "DISCTOTAL":
      return /^\d+$/.test(value) && Number(value) > 0 ? value : undefined;
    case "BARCODE": {
      const code = value.replace(/[\s-]/g, "");
      if (!/^\d{12,13}$/.test(code)) return;
      const sum = Array.from(code.padStart(13, "0")).reduce((n, c, i) => n + Number(c) * (i % 2 ? 3 : 1), 0);
      return sum % 10 === 0 ? code : undefined;
    }
    case "ALBUM":
    case "ALBUMARTIST":
    case "LABEL":
      return value;
  }
}

export function propose(ctx: AlbumContext, tracks: TrackView[], remote?: OnlineFill, intl?: IntlTitles) {
  const rows: Proposal[] = [];
  const { required, recommended, album } = ctx.schema;
  const keys = new Set([...required, ...recommended]);
  const values = (id: number, k: string) => lookup(ctx.tags[id] ?? {}, k) ?? [];
  const all = tracks.map((t) => t.id);
  const added = new Set<string>();
  const add = (p: Proposal) => {
    if (!added.has(p.key)) {
      rows.push(p);
      added.add(p.key);
    }
  };
  const shared = new Set([
    ...album,
    "ALBUM",
    "DATE",
    "ALBUMARTIST",
    "LABEL",
    "CATALOGNUMBER",
    "BARCODE",
    "PUBLISHER",
    "DISCTOTAL",
    "EDITION",
  ]);
  const removed = (ids: number[], tag: string) => ids.some((id) => ctx.removed?.[id]?.includes(tag));
  const filled = (id: number, tag: string) => values(id, tag).some((v) => v.trim());
  const aliases = new Set<string>();
  for (const [field, hint] of Object.entries(ctx.publication ?? {})) {
    const tag = hint.tag ?? field;
    const name = hint.tag ? values(hint.ids[0]!, "TITLE")[0] ?? tracks.find(track => track.id === hint.ids[0])?.filename : undefined;
    const source = (name ? name + " · " : "") + Object.entries(hint.sources).map(([k, values]) => k + " · " + values.join(" / ")).join(" · ");
    aliases.add(tag);
    const ids = hint.value || hint.editable ? hint.ids : [];
    add({ key: idOf(tag, hint.ids), tag, ids, current: hint.value || hint.editable ? "" : source, value: hint.value ?? "",
      required: required.includes(tag), selected: false, alias: source, editableAlias: hint.editable, barcodeStatus: hint.barcode_status, conflict: hint.conflict, scope: "album" });
  }
  if (ctx.edition_hint !== undefined && !aliases.has("EDITION") && all.length && !removed(all, "EDITION") && all.every(id => !filled(id, "EDITION"))) {
    add({ key: idOf("EDITION", all), tag: "EDITION", ids: all, current: "", value: ctx.edition_hint ?? "",
      required: required.includes("EDITION"), selected: false, fromTitle: !!ctx.edition_hint, scope: "album" });
  }
  const offered = new Map<string, Set<number>>();
  for (const f of [...(remote?.fields ?? []), ...(remote?.differs ?? [])]) {
    const replace = "severity" in f;
    if (!keys.has(f.tag) || aliases.has(f.tag)) continue;
    // Provider proofs bind the whole group. Never narrow a stale offer to a subset of tracks.
    const targets = new Set(f.track_ids);
    const ids = all.filter((id) => targets.has(id));
    if (!ids.length || ids.length !== f.track_ids.length || ids.some((id) => filled(id, f.tag) !== replace)) continue;
    if (f.name_class) {
      if (!remote?.confirmed || f.release !== remote.chosen) continue;
      const artist = f.tag === "ARTIST" || f.tag === "ALBUMARTIST";
      add({
        key: idOf(f.tag, ids, replace), tag: f.tag, ids, current: f.current.join(" / "), value: f.value,
        required: required.includes(f.tag), selected: f.ticked && !removed(ids, f.tag),
        scope: artist ? "artist" : f.tag === "ALBUM" ? "album" : "track", online: f, replace,
      });
      if (!replace) {
        const covered = offered.get(f.tag) ?? new Set<number>();
        for (const id of ids) covered.add(id);
        offered.set(f.tag, covered);
      }
      continue;
    }
    const conflict = f.current.some((v) => v.trim() !== f.value);
    const eligible =
      !replace &&
      !conflict &&
      !!f.value.trim() &&
      f.level !== "hint" &&
      !!remote?.confirmed &&
      remote.chosen === f.release &&
      !removed(ids, f.tag) &&
      !f.reasons?.some((reason) => reason === "removed" || reason === "existing_value");
    const safe = eligible && f.ticked;
    // The general online lookup also leaves manually confirmed editions and YEAR-only dates
    // unticked. Album review can fill required gaps from the chosen edition in either case.
    const requiredAlbumFill = eligible && shared.has(f.tag) && required.includes(f.tag) &&
      (!f.current.length || f.reasons?.includes("year_only") ||
        remote.release_candidates?.some((r) => r.id === f.release && r.confidence !== "full"));
    add({
      key: idOf(f.tag, ids, replace),
      tag: f.tag,
      ids,
      current: replace ? f.current.join(" / ") : "",
      value: f.value,
      required: required.includes(f.tag),
      selected: (safe && required.includes(f.tag)) || !!requiredAlbumFill,
      safe,
      conflict,
      scope: shared.has(f.tag) ? "album" : "track",
      online: f,
      replace,
    });
    if (!replace) offered.set(f.tag, targets);
  }
  for (const tag of keys) {
    if (aliases.has(tag) || !shared.has(tag) || tag.endsWith("_INTL")) continue;
    const ids = all.filter((id) => !filled(id, tag) && !offered.get(tag)?.has(id));
    const present = [
      ...new Set(
        all
          .flatMap((id) => values(id, tag))
          .map((v) => v.trim())
          .filter(Boolean),
      ),
    ];
    const groups = new Set(
      all
        .map((id) =>
          values(id, tag)
            .map((v) => v.trim())
            .filter(Boolean),
        )
        .filter((group) => group.length)
        .map((group) => JSON.stringify(group)),
    );
    const conflict = groups.size > 1;
    if (!ids.length && (rows.some((r) => r.tag === tag) || (!required.includes(tag) && !conflict))) continue;
    const common =
      ids.length &&
      present.length === 1 &&
      !all.some((id) => values(id, tag).length > 1) &&
      !removed(ids, tag) &&
      !rows.some((r) => r.tag === tag)
        ? commonValue(tag, present[0]!, ctx.precision)
        : undefined;
    const current = ids.length ? "" : present.join(" / ");
    add({
      key: idOf(tag, ids),
      tag,
      ids,
      current,
      value: common ?? current,
      required: required.includes(tag),
      conflict,
      present: ids.length ? present : undefined,
      selected: !!common && required.includes(tag),
      safe: !!common,
      scope: "album",
      consensus: !!common,
    });
  }
  // A total belongs to a disc. Only group tracks with a known disc and never infer
  // a declared count from the number of purchased files.
  const grouped = new Set<number>();
  if (required.includes("TRACKTOTAL") && !shared.has("TRACKTOTAL")) {
    const discs = new Map<number, number[]>();
    for (const track of tracks) {
      if (filled(track.id, "TRACKTOTAL") || offered.get("TRACKTOTAL")?.has(track.id)) continue;
      const number = values(track.id, "DISCNUMBER")[0]?.split("/")[0]?.trim();
      const disc = number ? Number(number) : track.disc ?? track.suggested_disc;
      if (!disc || !Number.isSafeInteger(disc) || disc < 1) continue;
      if (!discs.has(disc)) discs.set(disc, []);
      discs.get(disc)!.push(track.id);
      grouped.add(track.id);
    }
    for (const [disc, ids] of discs) {
      add({ key: idOf("TRACKTOTAL", ids), tag: "TRACKTOTAL", disc, ids, current: "", value: "",
        required: true, selected: false, scope: "album" });
    }
  }
  // Fill missing per-track fields individually. Never infer disc totals from a partial purchase.
  for (const id of all) {
    for (const tag of keys) {
      if (shared.has(tag) || tag.endsWith("_INTL") || values(id, tag).some((v) => v.trim()) || !required.includes(tag))
        continue;
      if (offered.get(tag)?.has(id) || (tag === "TRACKTOTAL" && grouped.has(id))) continue;
      add({ key: idOf(tag, [id]), tag, ids: [id], current: "", value: "", required: true, selected: false, scope: "track" });
    }
  }
  const offer = (f: IntlField) => {
    if (f.ambiguous || !["TITLE", "ALBUM"].includes(f.tag) || !keys.has(f.tag)) return;
    // Latin catalogue corrections belong to the standard field. Keep translations independent.
    if (!hasCjk(f.current) && !f.existing && !f.candidates.some(c => !c.style_only &&
      (c.release !== intl?.chosen || hasNonLatin(f.current)))) return;
    if (
      !f.track_ids.length ||
      f.track_ids.some((id) => !ctx.tags[id] || values(id, f.tag).length !== 1 || values(id, f.intl_tag).length > 1)
    )
      return;
    const rec = recommendation(f);
    const value = rec?.value ?? f.existing ?? f.candidates[0]?.value ?? "";
    const candidate = rec ?? f.candidates[0];
    const unique = f.candidates.every(c => c.value === value || c.release !== intl?.chosen);
    add({
      key: idOf(f.intl_tag, f.track_ids),
      tag: f.intl_tag,
      ids: f.track_ids,
      current: f.existing ?? "",
      original: f.current,
      value,
      required: required.includes(f.intl_tag),
      selected:
        !f.existing &&
        !!intl?.chosen && candidate?.release === intl.chosen &&
        !candidate.note && unique && !!value.trim() && value.trim() !== f.current.trim() &&
        !candidate.style_only && hasNonLatin(f.current) &&
        !removed(f.track_ids, f.intl_tag) &&
        !f.track_ids.some((id) => filled(id, f.intl_tag)),
      scope: f.tag === "ALBUM" ? "album" : "track",
      intl: f,
    });
  };
  const intlCovered = new Set<string>();
  intl?.fields.forEach((f) => {
    for (const id of f.track_ids) intlCovered.add(f.tag + ":" + id);
    offer(f);
  });
  // Preserve the ability to type a missing translation without a network connection.
  for (const tag of ["TITLE", "ALBUM"] as const) {
    const groups = new Map<string, number[]>();
    for (const id of all) {
      const original = values(id, tag)[0];
      if (!original || !hasCjk(original) || filled(id, tag + "_INTL") || intlCovered.has(tag + ":" + id)) continue;
      const key = tag === "TITLE" ? String(id) : original;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(id);
    }
    for (const group of groups.values())
      offer({
        tag,
        intl_tag: tag + "_INTL",
        current: values(group[0]!, tag)[0]!,
        existing: null,
        candidates: [],
        recommended: null,
        track_ids: group,
      });
  }
  return rows;
}

export function compile(rows: Proposal[], choices: Choices) {
  const out: Pick<Decision, "edits" | "intl_edits" | "local_edits"> = { edits: [], intl_edits: [], local_edits: [] };
  const primaryReplaced = new Set<string>();
  for (const p of rows) {
    if (p.intl) continue;
    const choice = selection(p, choices),
      value = choice.value.trim();
    if (!choice.checked || !value || value === p.current || !p.ids.length) continue;
    for (const id of p.ids) primaryReplaced.add(`${p.tag}:${id}`);
    if (p.online && !choice.manual) {
      const { expected, source, release, proposal_id } = p.online;
      out.edits.push({ tag: p.tag, track_ids: p.ids, value, expected, source, release, proposal_id, replace: p.replace });
    } else {
      out.local_edits.push({
        tag: p.tag,
        track_ids: p.ids,
        value,
        source: p.alias && !(p.editableAlias && choice.manual) ? "alias" : p.consensus && !choice.manual ? "consensus" : "manual",
      });
    }
  }
  for (const p of rows) {
    if (!p.intl) continue;
    const choice = selection(p, choices),
      value = choice.value.trim();
    if (!choice.checked || !value || value === p.current || !p.ids.length) continue;
    const replaced = p.ids.some((id) => primaryReplaced.has(`${p.intl!.tag}:${id}`));
    const cand = choice.candidate === undefined
      ? p.intl.candidates.find((c) => c.value === value)
      : p.intl.candidates[choice.candidate];
    const edit = choice.manual || !cand || replaced
      ? { tag: p.intl.tag, track_ids: p.ids, value }
      : toEdit(p.intl, value, cand);
    out.intl_edits.push(edit);
  }
  return out;
}

// Give the wizard an editable primary name and an optional translation even offline.
// Never flatten multi-value fields or change the track set of a provider offer.
export function withNameEditors(ctx: AlbumContext, tracks: TrackView[], proposals: Proposal[], intl?: IntlTitles) {
  const result = [...proposals];
  const schema = new Set([...ctx.schema.required, ...ctx.schema.recommended]);
  for (const tag of ["ALBUM", "TITLE"] as const) {
    if (!schema.has(tag)) continue;
    const variant = tag + "_INTL";
    const scope = tag === "ALBUM" ? "album" : "track";
    const covered = new Set(result.filter(p => p.tag === tag).flatMap(p => p.ids));
    const translated = new Set(result.filter(p => p.tag === variant).flatMap(p => p.ids));
    const ambiguous = new Set(intl?.fields.filter(f => f.tag === tag && f.ambiguous).flatMap(f => f.track_ids));
    const groups = new Map<string, number[]>();
    for (const { id } of tracks) {
      const tags = ctx.tags[id] ?? {};
      const current = lookup(tags, tag) ?? [];
      if (current.length !== 1 || !current[0]?.trim()) continue;
      const existing = lookup(tags, variant) ?? [];
      const key = tag === "TITLE" ? String(id) : JSON.stringify([current, existing, covered.has(id),
        translated.has(id), ambiguous.has(id)]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(id);
    }
    for (const ids of groups.values()) {
      const id = ids[0]!;
      const tags = ctx.tags[id]!;
      const current = lookup(tags, tag)![0]!;
      const existing = lookup(tags, variant) ?? [];
      if (!covered.has(id)) result.push({
        key: idOf(tag, ids, true), tag, ids, current, value: current, scope, selected: false,
        required: ctx.schema.required.includes(tag), replace: true,
      });
      if (!translated.has(id) && !ambiguous.has(id) && existing.length <= 1) result.push({
        key: idOf(variant, ids), tag: variant, ids, current: existing[0] ?? "", value: existing[0] ?? "",
        scope, selected: false, required: false, original: current,
        intl: { tag, intl_tag: variant, track_ids: ids, current, existing: existing[0] ?? null, candidates: [], recommended: null },
      });
    }
  }
  // Pair single-credit artist edition offers with an editable *_INTL slot for atomic pairing/swapping.
  const artistVariantKeys = new Set(result.filter((p) => p.intl).map((p) => p.key));
  for (const p of proposals) {
    if (p.scope !== "artist" || (p.tag !== "ARTIST" && p.tag !== "ALBUMARTIST") || !p.ids.length) continue;
    const variant = p.tag + "_INTL";
    const key = idOf(variant, p.ids);
    if (artistVariantKeys.has(key)) continue;
    const firstTags = ctx.tags[p.ids[0]!] ?? {};
    const existing = lookup(firstTags, variant) ?? [];
    if (existing.length > 1) continue;
    const intlField = intl?.fields.find(
      (f) => f.tag === p.tag && f.track_ids.length === p.ids.length && f.track_ids.every((id, i) => id === p.ids[i]),
    );
    artistVariantKeys.add(key);
    result.push({
      key,
      tag: variant,
      ids: p.ids,
      current: existing[0] ?? "",
      value: intlField?.candidates[intlField.recommended ?? -1]?.value ?? existing[0] ?? "",
      scope: "artist",
      selected: false,
      required: false,
      original: p.current,
      intl: intlField ?? {
        tag: p.tag,
        intl_tag: variant,
        track_ids: p.ids,
        current: p.current,
        existing: existing[0] ?? null,
        candidates: [],
        recommended: null,
      },
    });
  }
  return result.filter(p => p.tag !== "ALBUM" || p.ids.length || !result.some(r => r.tag === "ALBUM" && r.ids.length));
}
