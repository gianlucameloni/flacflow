import type { AlbumContext, ExportDestinationSummary, NameMode, NameScope } from "../../api/normalization";
import type { TrackView } from "../../api/types";
import { hasNonLatin } from "../../grid/intl";
import { lookup } from "../../grid/tags";
import { type Choices, type Proposal, selection, sourceOf } from "./decisions";

const SAME_TYPOGRAPHY: Record<string, string> = {
  "’": "'", "‘": "'", "“": '"', "”": '"', "‐": "-", "‑": "-", "，": ",", "：": ":",
};

export function sameSpelling(a: string, b: string): boolean {
  return a.trim().normalize("NFC") === b.trim().normalize("NFC");
}

function styleKey(value: string): string {
  return value
    .normalize("NFC")
    .replace(/[’‘“”‐‑，：]/g, (ch) => SAME_TYPOGRAPHY[ch] ?? ch)
    .toLowerCase()
    .replace(/\s+/g, "");
}

export function isEditorialVariant(a: string, b: string): boolean {
  return !!b.trim() && !sameSpelling(a, b) && styleKey(a) === styleKey(b);
}

export interface DiffPart {
  text: string;
  changed: boolean;
}

/** Compute minimal character-level diff parts when comparing same-script strings. */
export function styleDiffParts(local: string, target: string): DiffPart[] {
  if (!local || !target || hasNonLatin(local) !== hasNonLatin(target) || sameSpelling(local, target)) {
    return [{ text: target, changed: false }];
  }
  const a = [...local];
  const b = [...target];
  let prefix = 0;
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) prefix++;
  let suffix = 0;
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix++;
  }
  const start = b.slice(0, prefix).join("");
  const mid = b.slice(prefix, b.length - suffix).join("");
  const end = suffix ? b.slice(b.length - suffix).join("") : "";
  const out: DiffPart[] = [];
  if (start) out.push({ text: start, changed: false });
  if (mid) out.push({ text: mid, changed: true });
  if (end) out.push({ text: end, changed: false });
  return out.length ? out : [{ text: target, changed: false }];
}

export interface ExportProjection {
  main: string;
  original: string;
  intl: string;
}

/** Faithful client-side projection mirroring backend/flacflow/core/intl_compose.py. */
export function projectExportName(
  primary: string,
  intl: string,
  intlTitlesMode = "intl_keep",
  fmt = "{original} ({international})",
): ExportProjection {
  const cleanIntl = intl.trim();
  if (!cleanIntl || sameSpelling(primary, cleanIntl)) {
    return { main: primary, original: "", intl: "" };
  }
  const isCompose = intlTitlesMode.startsWith("compose");
  const isIntl = intlTitlesMode.startsWith("intl");
  const keepIntl = ["keep", "compose_keep", "off_both", "intl_both", "compose_both"].includes(intlTitlesMode);
  const keepOrig = ["intl_keep", "off_both", "intl_both", "compose_both"].includes(intlTitlesMode);

  let main = primary;
  if (isCompose) {
    main = isEditorialVariant(primary, cleanIntl)
      ? cleanIntl
      : fmt.replace("{original}", primary).replace("{international}", cleanIntl);
  } else if (isIntl) {
    main = cleanIntl;
  }
  return {
    main,
    original: keepOrig ? primary : "",
    intl: keepIntl ? cleanIntl : "",
  };
}

export function isIntlPrimaryMode(intlTitlesMode?: string): boolean {
  return !!intlTitlesMode && intlTitlesMode.startsWith("intl");
}

export function preferredExportDest(ctx: AlbumContext): ExportDestinationSummary | undefined {
  const list = ctx.export_destinations ?? [];
  return list.find((d) => d.format === "flac") ?? list[0];
}

const NAME_TAGS = new Set(["ARTIST", "ALBUMARTIST", "ALBUM", "TITLE"]);
const NAME_INTL_TAGS = new Set(["ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"]);
const NAME_ORIG_TAGS = new Set(["ARTIST_ORIGINAL", "ALBUMARTIST_ORIGINAL", "ALBUM_ORIGINAL", "TITLE_ORIGINAL"]);

export function isNameTag(tag: string): boolean {
  return NAME_TAGS.has(tag) || NAME_INTL_TAGS.has(tag);
}

export function proposalScopeOf(p: Proposal): NameScope | null {
  if (p.tag === "ARTIST" || p.tag === "ALBUMARTIST" || p.tag === "ARTIST_INTL" || p.tag === "ALBUMARTIST_INTL") {
    return "artist";
  }
  if (p.tag === "ALBUM" || p.tag === "ALBUM_INTL") return "album";
  if (p.tag === "TITLE" || p.tag === "TITLE_INTL") return "title";
  return null;
}

/** True when local and edition values differ in script (e.g. Latin <-> Japanese/Korean/Chinese). */
export function hasDifferentScripts(proposals: Proposal[]): boolean {
  for (const p of proposals) {
    if (p.intl && p.original) {
      const cand = p.value || p.intl.candidates[0]?.value || "";
      if (cand && !sameSpelling(p.original, cand) && hasNonLatin(p.original) !== hasNonLatin(cand)) {
        return true;
      }
      continue;
    }
    if (!NAME_TAGS.has(p.tag)) continue;
    const remote = p.online?.value ?? p.value;
    if (p.current && remote && !sameSpelling(p.current, remote) && hasNonLatin(p.current) !== hasNonLatin(remote)) {
      return true;
    }
  }
  return false;
}

export function hasStoredOriginalTags(ctx: AlbumContext, tracks: TrackView[]): boolean {
  return tracks.some((tr) => {
    const tags = ctx.tags[tr.id] ?? tr.tags;
    return [...NAME_ORIG_TAGS].some((key) => (lookup(tags, key) ?? []).some((v) => v.trim()));
  });
}

/**
 * Adaptive visibility rule:
 * Internationalization controls appear ONLY when genuinely relevant:
 * - non-Latin script in local files or chosen edition, OR
 * - pre-existing *_INTL / *_ORIGINAL tags, OR
 * - user explicitly enabled variants (forceIntl) or typed an *_INTL value.
 */
export function isIntlContext(
  ctx: AlbumContext,
  tracks: TrackView[],
  proposals: Proposal[],
  choices: Choices,
  forceIntl: boolean,
): boolean {
  if (forceIntl) return true;
  for (const tr of tracks) {
    const tags = ctx.tags[tr.id] ?? tr.tags;
    for (const key of NAME_TAGS) {
      if ((lookup(tags, key) ?? []).some(hasNonLatin)) return true;
    }
    for (const key of [...NAME_INTL_TAGS, ...NAME_ORIG_TAGS]) {
      if ((lookup(tags, key) ?? []).some((v) => v.trim())) return true;
    }
  }
  for (const p of proposals) {
    if (NAME_TAGS.has(p.tag)) {
      if (hasNonLatin(p.current) || hasNonLatin(p.value)) return true;
    }
    if (NAME_INTL_TAGS.has(p.tag)) {
      const pick = selection(p, choices);
      if (p.current.trim() || (pick.checked && pick.value.trim()) || p.intl?.candidates.some((c) => !c.style_only)) {
        return true;
      }
    }
  }
  return false;
}

export function availableModes(proposals: Proposal[], hasOriginals: boolean): NameMode[] {
  return hasDifferentScripts(proposals) || hasOriginals
    ? ["pair", "adopt", "fill"]
    : ["style", "adopt", "fill"];
}

export function recommendedMode(remote: boolean, proposals: Proposal[], hasOriginals: boolean): NameMode {
  if (!remote) return hasOriginals ? "pair" : "fill";
  return hasDifferentScripts(proposals) || hasOriginals ? "pair" : "style";
}

function pairKeyOf(tag: string, ids: number[]): string {
  return `${tag}:${ids.join(",")}`;
}

/** Shared pending check for Step 2 (Names) and Step 4 (Summary) so both stay in sync. */
export function isPendingNameProposal(
  primary: Proposal,
  variant: Proposal | undefined,
  choices: Choices,
  decisions: Record<string, "use" | "keep"> = {},
): { pendingWarn: boolean; pendingReview: boolean } {
  const base = selection(primary, choices);
  const alt = variant ? selection(variant, choices) : undefined;
  const effectiveIntl = alt?.checked ? alt.value : variant?.current ?? "";
  const cls = primary.online?.name_class;
  const dec = decisions[primary.key];
  const edVal = primary.online?.value ?? "";
  const pendingWarn = cls === "warning" && !dec;
  const pendingReview =
    cls === "review" &&
    !dec &&
    !base.checked &&
    !base.manual &&
    !!edVal &&
    !sameSpelling(edVal, primary.current) &&
    !sameSpelling(edVal, effectiveIntl);
  return { pendingWarn, pendingReview };
}

/**
 * Apply an album-level NameMode (and optional per-section overrides) across all name proposals.
 * Preserves explicit manual user overrides and never auto-checks duration/version warnings.
 */
export function applyNameMode(
  mode: NameMode,
  scope: Partial<Record<NameScope, NameMode>>,
  swapAll: boolean,
  proposals: Proposal[],
  choices: Choices,
  decisions: Record<string, "use" | "keep"> = {},
): Choices {
  const next: Choices = { ...choices };
  const variantsByBase = new Map<string, Proposal>();
  for (const p of proposals) {
    if (p.intl) variantsByBase.set(pairKeyOf(p.intl.tag, p.ids), p);
  }

  const keepManual = (p: Proposal) => !!choices[p.key]?.manual;

  for (const p of proposals) {
    if (!NAME_TAGS.has(p.tag)) continue;
    const sec = proposalScopeOf(p);
    if (!sec) continue;
    const activeMode = scope[sec] ?? mode;
    const variant = variantsByBase.get(pairKeyOf(p.tag, p.ids));
    const edVal = p.online?.value ?? "";
    const localVal = p.current;
    const cls = p.online?.name_class;
    const dec = decisions[p.key];

    const setPrimary = (value: string, checked: boolean, manual = false) => {
      if (keepManual(p)) return;
      next[p.key] = { ...selection(p, {}), value, checked, manual, sourceId: sourceOf(p) };
    };
    const setVariant = (value: string, checked: boolean, manual = false, candidate?: number) => {
      if (!variant || keepManual(variant)) return;
      next[variant.key] = {
        ...selection(variant, {}),
        value,
        checked: checked && !!value.trim() && !sameSpelling(value, variant.current),
        manual,
        candidate,
        sourceId: sourceOf(variant),
      };
    };

    // Warnings stay held unless explicitly confirmed by the user.
    if (cls === "warning" && dec !== "use") {
      setPrimary(p.value, false);
      if (variant && !variant.current) setVariant(variant.current, false);
      continue;
    }

    // Explicit "keep local" decision wins over mode.
    if (dec === "keep") {
      setPrimary(p.value, false);
      if (variant && !variant.current) setVariant(variant.current, false);
      continue;
    }

    if (activeMode === "fill") {
      setPrimary(p.value, cls === "missing" && !localVal.trim() && !!edVal.trim());
      if (variant) setVariant(variant.current, false);
      continue;
    }

    if (activeMode === "style") {
      const apply =
        dec === "use" ||
        cls === "missing" ||
        cls === "style" ||
        (!!edVal && isEditorialVariant(localVal, edVal));
      setPrimary(p.value, apply && !!edVal && !sameSpelling(localVal, edVal));
      if (variant && !variant.current) setVariant(variant.current, false);
      continue;
    }

    if (activeMode === "adopt") {
      const apply = !!edVal && !sameSpelling(localVal, edVal);
      setPrimary(p.value, apply);
      // Preserve any existing stored translation; do not invent new _INTL.
      if (variant && !variant.current) setVariant(variant.current, false);
      continue;
    }

    // activeMode === "pair"
    if (edVal && localVal && !sameSpelling(localVal, edVal) && hasNonLatin(localVal) !== hasNonLatin(edVal)) {
      const localIsNative = hasNonLatin(localVal);
      const wantOrigEdition = !localIsNative; // Latin local + Non-Latin edition -> Edition to Primary, Local to _INTL!
      const effectiveOrigEdition = swapAll ? !wantOrigEdition : wantOrigEdition;

      if (effectiveOrigEdition) {
        // Edition -> Primary, Local -> _INTL
        setPrimary(edVal, true, false);
        setVariant(localVal, true, false);
      } else {
        // Local -> Primary, Edition -> _INTL
        setPrimary(edVal, false, false);
        const candIdx = variant?.intl?.candidates.findIndex((c) => sameSpelling(c.value, edVal)) ?? -1;
        setVariant(edVal, true, false, candIdx >= 0 ? candIdx : undefined);
      }
      continue;
    }

    // Same script under "pair" mode: handle style, missing, or catalog variant suggestions
    if (cls === "missing" || cls === "style" || dec === "use" || (!!edVal && isEditorialVariant(localVal, edVal))) {
      setPrimary(p.value, !!edVal && !sameSpelling(localVal, edVal));
    } else {
      setPrimary(p.value, false);
    }

    if (variant) {
      const def = selection(variant, {});
      if (swapAll && def.checked && def.value && localVal && hasNonLatin(localVal) !== hasNonLatin(def.value)) {
        // Swapping a non-Latin local with a catalog Latin variant
        setPrimary(def.value, true, false);
        setVariant(localVal, true, false);
      } else {
        setVariant(def.value, def.checked, false, def.candidate);
      }
    }
  }

  return next;
}
