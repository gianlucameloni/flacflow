import { ArrowLeftRight, Globe, Split } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import type { AlbumContext, NameMode, NameScope, RuleMode } from "../../api/normalization";
import type { IntlArtistCredit, TrackView } from "../../api/types";
import { hasNonLatin } from "../../grid/intl";
import { lookup } from "../../grid/tags";
import { tMsg, useT } from "../../i18n";
import {
  type Occurrence,
  compose,
  confirmLayout,
  distinctCredits,
  effectiveVariant,
  knownVariants,
  layoutVariants,
  occurrences,
  people,
  resolved,
  setVariant,
  updateCredits,
} from "../albumCreditDraft";
import { EditCredit, Names, artistVariants, useAlbumCredits } from "../AlbumArtists";
import { MatchReasons, SOURCE_NAME, SourceChip, chipText } from "../intlShared";
import { Alert } from "../ui/Alert";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { ArtistOffers, type EditionReview, groupArtistOffers, selectedCredits } from "./ArtistOffers";
import { type Choices, type Proposal, keptArtist, selection, sourceOf } from "./decisions";
import { numberOf } from "./MatrixReview";
import {
  applyNameMode,
  availableModes,
  hasStoredOriginalTags,
  isEditorialVariant,
  isIntlContext,
  isIntlPrimaryMode,
  isPendingNameProposal,
  preferredExportDest,
  projectExportName,
  recommendedMode,
  sameSpelling,
  styleDiffParts,
} from "./nameMode";
import { Segmented } from "../ui/Tabs";
import { FilterChip } from "../ui/FilterChip";

interface Props {
  albumId: number;
  ctx: AlbumContext;
  tracks: TrackView[];
  includeRules: RuleMode;
  remote: boolean;
  edition?: string;
  siblingLookup: boolean;
  onSiblingLookup: () => void;
  proposals: Proposal[];
  editionReview: EditionReview;
  choices: Choices;
  credits: CreditEdit[];
  suggestions?: IntlArtistCredit[];
  mode?: NameMode;
  scope: Partial<Record<NameScope, NameMode>>;
  swapAll: boolean;
  forceIntl: boolean;
  decisions: Record<string, "use" | "keep">;
  onModeChange: (mode: NameMode) => void;
  onScopeChange: (sec: NameScope, value?: NameMode) => void;
  onSwapAll: () => void;
  onToggleForceIntl: (next: boolean) => void;
  onChangeChoices: (next: Choices, label?: string, retained?: CreditEdit[]) => void;
  onChangeCredits: (next: CreditEdit[], label?: string) => void;
  onDecide: (updates: Record<string, "use" | "keep" | undefined>, nextChoices: Choices, label?: string) => void;
  onEditingChange: (editing: boolean) => void;
  onClearManual?: () => void;
  initialFilter?: "all" | "check" | "changed" | "manual";
  disabled?: boolean;
}

type Filter = "all" | "check" | "changed" | "manual";

function DiffText({ local, target }: { local: string; target: string }) {
  return (
    <>
      {styleDiffParts(local, target).map((part, i) =>
        part.changed ? (
          <mark key={i} className="norm-diff-mark">
            {part.text}
          </mark>
        ) : (
          <span key={i}>{part.text}</span>
        ),
      )}
    </>
  );
}

export function NamesReview({
  albumId,
  ctx,
  tracks,
  includeRules,
  remote,
  siblingLookup,
  onSiblingLookup,
  proposals,
  editionReview,
  choices,
  credits,
  suggestions,
  mode,
  scope,
  swapAll,
  forceIntl,
  decisions,
  onModeChange,
  onScopeChange,
  onSwapAll,
  onToggleForceIntl,
  onChangeChoices,
  onChangeCredits,
  onDecide,
  onEditingChange,
  initialFilter = "all",
  disabled,
}: Props) {
  const t = useT();
  const [filter, setFilter] = useState<Filter>(initialFilter);
  const [openCredit, setOpenCredit] = useState<string>();
  const beforeArtistInput = useRef<{ choices: Choices; credits: CreditEdit[] } | null>(null);
  const [artistDrafts, setArtistDrafts] = useState<Record<string, string>>({});
  const [showAliases, setShowAliases] = useState(false);
  const variantInputs = useRef(new Map<string, HTMLInputElement>());
  const [destIdx, setDestIdx] = useState(0);
  const opener = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setFilter(initialFilter);
  }, [initialFilter]);

  const creditsQuery = useAlbumCredits(albumId, includeRules);
  const trackNames = new Map(
    tracks.map((tr) => [
      tr.id,
      [tr.disc, lookup(tr.tags, "TRACKNUMBER")?.[0], lookup(tr.tags, "TITLE")?.[0] || tr.filename]
        .filter(Boolean)
        .join(" · "),
    ]),
  );
  const positions = new Map(tracks.map((tr) => [tr.id, numberOf(tr)]));

  const hasOriginals = hasStoredOriginalTags(ctx, tracks);
  const modes = availableModes(proposals, hasOriginals);
  const activeMode = mode ?? recommendedMode(remote, proposals, hasOriginals);
  const intlActive = isIntlContext(ctx, tracks, proposals, choices, forceIntl);

  const destinations = ctx.export_destinations ?? [];
  const activeDest = destinations[destIdx] ?? preferredExportDest(ctx);
  const intlModeStr = activeDest?.intl_titles ?? "intl_keep";
  const intlFmt = ctx.intl_format ?? "{original} ({international})";

  // Pair primary name proposals (ALBUM, TITLE, ARTIST, ALBUMARTIST) with their *_INTL proposals
  const variantsByBase = new Map<string, Proposal>();
  for (const p of proposals) {
    if (p.intl) variantsByBase.set(`${p.intl.tag}:${p.ids.join(",")}`, p);
  }

  const trackOrder = new Map<number, [number, number, number]>(
    tracks.map((tr, idx) => {
      const discRaw = lookup(tr.tags, "DISCNUMBER")?.[0]?.split("/")[0]?.trim();
      const disc = discRaw ? parseInt(discRaw, 10) : (tr.disc ?? tr.suggested_disc ?? 0);
      const numRaw = lookup(tr.tags, "TRACKNUMBER")?.[0]?.split("/")[0]?.trim();
      const num = numRaw ? parseInt(numRaw, 10) : Number.MAX_SAFE_INTEGER;
      return [
        tr.id,
        [Number.isFinite(disc) ? disc : 0, Number.isFinite(num) ? num : Number.MAX_SAFE_INTEGER, idx],
      ];
    }),
  );

  const albumPrimaries = proposals.filter((p) => p.tag === "ALBUM" && p.ids.length > 0);
  const trackPrimaries = proposals
    .filter((p) => p.tag === "TITLE" && p.ids.length > 0)
    .sort((a, b) => {
      const ka = trackOrder.get(a.ids[0]!) ?? [0, Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER];
      const kb = trackOrder.get(b.ids[0]!) ?? [0, Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER];
      return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2];
    });
  const artistPrimaries = proposals.filter((p) => (p.tag === "ARTIST" || p.tag === "ALBUMARTIST") && p.ids.length > 0);

  // Build credit rows for the Artisti section (combining existing credits + any missing artist fill offers).
  // Put ALBUMARTIST rows at the top (right under the Fill ALBUMARTIST offer), then shared, then track ARTIST.
  const fills = selectedCredits(editionReview.offers, editionReview.choices);
  const creditRows = occurrences([...(creditsQuery.data?.credits ?? []), ...fills], credits);
  const roleRank = (group: Occurrence[]) => {
    const hasAlbumArtist = group.some((row) => row.base.tag === "ALBUMARTIST");
    const hasTrackArtist = group.some((row) => row.base.tag === "ARTIST");
    if (hasAlbumArtist && !hasTrackArtist) return 0;
    if (hasAlbumArtist && hasTrackArtist) return 1;
    return 2;
  };
  const creditGroups = distinctCredits(creditRows).sort((a, b) => roleRank(a) - roleRank(b));
  const groupedOffers = groupArtistOffers(editionReview, creditGroups);
  const artistReview = artistVariants(creditRows, suggestions);
  const missingArtistOffers = new Map([...(groupedOffers.get("") ?? [])]);
  for (const [owner, map] of groupedOffers) {
    if (!owner) continue;
    for (const [k, list] of map) {
      if (list.some((p) => !p.replace)) missingArtistOffers.set(`${owner}:${k}`, list);
    }
  }

  const setEditingCredit = (key?: string) => {
    setOpenCredit(key);
    onEditingChange(key !== undefined);
    if (!key) requestAnimationFrame(() => opener.current?.focus());
  };

  // Row status helpers for Album & Track name rows
  function rowState(primary: Proposal) {
    const variant = variantsByBase.get(`${primary.tag}:${primary.ids.join(",")}`);
    const base = selection(primary, choices);
    const alt = variant ? selection(variant, choices) : undefined;
    const effectivePrimary = base.checked ? base.value : primary.current;
    const effectiveIntl = alt?.checked ? alt.value : variant?.current ?? "";
    const cls = primary.online?.name_class;
    const dec = decisions[primary.key];
    const edVal = primary.online?.value ?? "";
    const { pendingWarn, pendingReview } = isPendingNameProposal(primary, variant, choices, decisions);
    const lostScript =
      !!primary.current &&
      !sameSpelling(effectivePrimary, primary.current) &&
      !sameSpelling(effectiveIntl, primary.current) &&
      hasNonLatin(effectivePrimary) !== hasNonLatin(primary.current);
    const changed =
      !sameSpelling(effectivePrimary, primary.current) ||
      (!!variant && !sameSpelling(effectiveIntl, variant.current));
    const manual = !!choices[primary.key]?.manual || (!!variant && !!choices[variant.key]?.manual);
    const needsCheck = pendingWarn || pendingReview || lostScript;
    return { variant, base, alt, effectivePrimary, effectiveIntl, cls, dec, edVal, pendingWarn, pendingReview, lostScript, changed, manual, needsCheck };
  }

  // Counts & guardrails across Album & Tracks
  const allNamePrimaries = [...albumPrimaries, ...trackPrimaries];
  const rowStates = new Map(allNamePrimaries.map((p) => [p.key, rowState(p)]));

  const invertedArtistRows = intlActive
    ? artistPrimaries.filter((p) => {
        if (editionReview.overridden.has(p.key)) return false;
        const s = rowState(p);
        if (s.variant && editionReview.overridden.has(s.variant.key)) return false;
        return !!s.effectiveIntl && hasNonLatin(s.effectiveIntl) && !hasNonLatin(s.effectivePrimary);
      })
    : [];

  const invertedRows = intlActive
    ? allNamePrimaries.filter((p) => {
        const s = rowStates.get(p.key)!;
        return !!s.effectiveIntl && hasNonLatin(s.effectiveIntl) && !hasNonLatin(s.effectivePrimary);
      })
    : [];

  const pendingDecisionRows = allNamePrimaries.filter((p) => {
    const s = rowStates.get(p.key)!;
    return s.pendingWarn || s.pendingReview;
  });

  const lostScriptRows = allNamePrimaries.filter((p) => rowStates.get(p.key)!.lostScript);

  const bareNativeCount =
    remote && !siblingLookup && intlActive
      ? allNamePrimaries.filter((p) => {
          const s = rowStates.get(p.key)!;
          return hasNonLatin(s.effectivePrimary) && !s.effectiveIntl;
        }).length
      : 0;

  // Count each visible credit once, including rows shared across tags or tracks.
  // Offers can describe a whole credit. Only effectiveVariant can treat one as a solo spelling.
  const paired = new Map(editionReview.paired.flatMap(edit => edit.track_ids.map(id => [edit.tag + id, edit.value] as const)));
  const soloVariants = new Map(paired);
  const replacedCredits = new Set<string>();
  for (const offer of editionReview.offers) {
    const variant = variantsByBase.get(`${offer.tag}:${offer.ids.join(",")}`);
    if (editionReview.overridden.has(offer.key)) continue;
    if (offer.replace && selection(offer, choices).checked) {
      // The edition owns the whole credit. Editing the local identity would undo that choice.
      for (const id of offer.ids) replacedCredits.add(offer.tag + id);
      continue;
    }
    if (!variant || editionReview.overridden.has(variant.key)) continue;
    const pick = selection(variant, choices);
    if (pick.checked) for (const id of offer.ids) soloVariants.set(offer.tag + id, pick.value);
  }
  const known = knownVariants(creditRows.filter((row) => !replacedCredits.has(row.base.tag + row.track)), soloVariants);
  const missingVariant = (row: Occurrence) => intlActive && row.edited && row.current.names.length > 1 &&
    row.current.names.some((name, i) => hasNonLatin(name) && !row.current.international[i]?.trim());
  const creditStates = creditGroups.map((group) => {
    const first = group[0]!;
    const offers = [...(groupedOffers.get(first.key)?.values() ?? [])].flat();
    const picks = offers.flatMap((offer) => {
      const variant = variantsByBase.get(`${offer.tag}:${offer.ids.join(",")}`);
      return (variant ? [offer, variant] : [offer])
        .filter((p) => !editionReview.overridden.has(p.key))
        .map((p) => selection(p, choices));
    });
    return {
      group,
      check: !resolved(first) || missingVariant(first),
      changed: first.edited || group.some(row => paired.has(row.base.tag + row.track)) || picks.some((pick) => pick.checked),
      manual: first.edited || picks.some((pick) => pick.manual),
    };
  });
  const visibleCredits = creditStates.filter((row) => filter === "all" || row[filter]);
  const showOffers = missingArtistOffers.size > 0 && !openCredit && filter !== "manual";
  const changedCount =
    allNamePrimaries.filter((p) => rowStates.get(p.key)!.changed).length +
    creditStates.filter((row) => row.changed).length;
  const checkCount =
    allNamePrimaries.filter((p) => rowStates.get(p.key)!.needsCheck).length +
    creditStates.filter((row) => row.check).length;
  const manualCount =
    allNamePrimaries.filter((p) => rowStates.get(p.key)!.manual).length +
    creditStates.filter((row) => row.manual).length;

  const hasPairedScript =
    intlActive &&
    allNamePrimaries.some((p) => {
      const s = rowStates.get(p.key)!;
      return !!s.effectiveIntl && hasNonLatin(s.effectivePrimary) !== hasNonLatin(s.effectiveIntl);
    });

  // Handlers for Album / Track rows
  function setSlot(primary: Proposal, slot: "o" | "i", value: string, manual: boolean, candidate?: number) {
    const variant = variantsByBase.get(`${primary.tag}:${primary.ids.join(",")}`);
    const next = { ...choices };
    if (slot === "o") {
      const trimmed = value.trim();
      next[primary.key] = {
        ...selection(primary, {}),
        value,
        manual,
        checked: !!trimmed && !sameSpelling(trimmed, primary.current),
        sourceId: sourceOf(primary),
      };
      // If user explicitly chose the exact edition value via dropdown, mark pending decision as "use"
      if (!manual && primary.online && sameSpelling(trimmed, primary.online.value)) {
        onDecide({ [primary.key]: "use" }, next, primary.tag);
        return;
      }
      if (!manual && sameSpelling(trimmed, primary.current) && primary.online) {
        onDecide({ [primary.key]: "keep" }, next, primary.tag);
        return;
      }
    } else if (variant) {
      const trimmed = value.trim();
      next[variant.key] = {
        ...selection(variant, {}),
        value,
        manual,
        candidate,
        checked: !!trimmed && !sameSpelling(trimmed, variant.current),
        sourceId: sourceOf(variant),
      };
    }
    onChangeChoices(next, primary.tag);
  }

  function swapRow(primary: Proposal) {
    const s = rowStates.get(primary.key)!;
    if (!s.variant || !s.effectiveIntl) return;
    const next = { ...choices };
    next[primary.key] = {
      ...selection(primary, {}),
      value: s.effectiveIntl,
      manual: true,
      checked: !sameSpelling(s.effectiveIntl, primary.current),
      sourceId: sourceOf(primary),
    };
    next[s.variant.key] = {
      ...selection(s.variant, {}),
      value: s.effectivePrimary,
      manual: true,
      checked: !sameSpelling(s.effectivePrimary, s.variant.current),
      sourceId: sourceOf(s.variant),
    };
    onChangeChoices(next, t("norm.swapAction"));
  }

  function keepBoth(targets: Proposal[]) {
    const next = applyNameMode("pair", {}, false, targets, choices, decisions);
    // For single-row "Conserva entrambi", ensure pair is applied cleanly even if current mode is "adopt"
    for (const p of targets) {
      const variant = variantsByBase.get(`${p.tag}:${p.ids.join(",")}`);
      if (!variant || !p.online?.value) continue;
      const localIsNative = hasNonLatin(p.current);
      if (localIsNative) {
        next[p.key] = { ...selection(p, {}), value: p.online.value, checked: false, manual: false, sourceId: sourceOf(p) };
        next[variant.key] = {
          ...selection(variant, {}),
          value: p.online.value,
          checked: true,
          manual: false,
          sourceId: sourceOf(variant),
        };
      } else {
        next[p.key] = { ...selection(p, {}), value: p.online.value, checked: true, manual: false, sourceId: sourceOf(p) };
        next[variant.key] = {
          ...selection(variant, {}),
          value: p.current,
          checked: true,
          manual: false,
          sourceId: sourceOf(variant),
        };
      }
    }
    onChangeChoices(next, t("norm.keepBoth"));
  }

  function decideRows(targets: Proposal[], action: "use" | "keep") {
    const next = { ...choices };
    const decPatch: Record<string, "use" | "keep"> = {};
    for (const p of targets) {
      decPatch[p.key] = action;
      const s = rowStates.get(p.key)!;
      const secMode = scope[p.tag === "ALBUM" ? "album" : "title"] ?? activeMode;
      if (action === "keep") {
        next[p.key] = { ...selection(p, {}), value: p.value, checked: false, manual: false, sourceId: sourceOf(p) };
      } else if (secMode === "pair" && s.edVal && p.current && hasNonLatin(p.current) !== hasNonLatin(s.edVal)) {
        if (hasNonLatin(p.current)) {
          next[p.key] = { ...selection(p, {}), value: s.edVal, checked: false, manual: false, sourceId: sourceOf(p) };
          if (s.variant) {
            next[s.variant.key] = {
              ...selection(s.variant, {}),
              value: s.edVal,
              checked: true,
              manual: false,
              sourceId: sourceOf(s.variant),
            };
          }
        } else {
          next[p.key] = { ...selection(p, {}), value: s.edVal, checked: true, manual: false, sourceId: sourceOf(p) };
          if (s.variant) {
            next[s.variant.key] = {
              ...selection(s.variant, {}),
              value: p.current,
              checked: true,
              manual: false,
              sourceId: sourceOf(s.variant),
            };
          }
        }
      } else {
        next[p.key] = { ...selection(p, {}), value: p.value, checked: true, manual: false, sourceId: sourceOf(p) };
      }
    }
    onDecide(decPatch, next, action === "use" ? t("norm.useEdition") : t("norm.keepCurrent"));
  }

  function fixInversions() {
    const next = { ...choices };
    for (const p of [...invertedArtistRows, ...invertedRows]) {
      const s = rowStates.get(p.key) ?? rowState(p);
      if (!s.variant) continue;
      next[p.key] = {
        ...selection(p, {}),
        value: s.effectiveIntl,
        manual: !p.online || !sameSpelling(s.effectiveIntl, p.online.value),
        checked: !sameSpelling(s.effectiveIntl, p.current),
        sourceId: sourceOf(p),
      };
      next[s.variant.key] = {
        ...selection(s.variant, {}),
        value: s.effectivePrimary,
        manual: true,
        checked: !sameSpelling(s.effectivePrimary, s.variant.current),
        sourceId: sourceOf(s.variant),
      };
    }
    onChangeChoices(next, t("norm.fixInversion"));
  }

  function renderSourceCell(primary: Proposal, slot: "o" | "i") {
    const s = rowStates.get(primary.key)!;
    const isOrig = slot === "o";
    const targetProposal = isOrig ? primary : s.variant!;
    const currentValue = isOrig ? s.effectivePrimary : s.effectiveIntl;
    const baseValue = isOrig ? primary.current : s.variant?.current ?? "";
    const pick = isOrig ? s.base : s.alt!;

    const options: { label: string; value: string; kind: "file" | "ed" | "cand"; candIdx?: number }[] = [];
    const push = (label: string, value: string, kind: "file" | "ed" | "cand", candIdx?: number) => {
      if (!value.trim() || options.some((o) => o.value === value)) return;
      options.push({ label, value, kind, candIdx });
    };
    push(t("norm.srcFile"), primary.current, "file");
    if (s.variant?.current) push(t("norm.srcFileIntl"), s.variant.current, "file");
    if (primary.online?.value) push(SOURCE_NAME[primary.online.source], primary.online.value, "ed");
    s.variant?.intl?.candidates.forEach((c, idx) => push(chipText(c), c.value, "cand", idx));

    const hit = options.find((o) => o.value === currentValue);
    const chipLabel = !currentValue.trim()
      ? t("norm.srcPick")
      : hit
        ? hit.kind === "file"
          ? t("norm.srcFile")
          : hit.kind === "ed"
            ? SOURCE_NAME[primary.online!.source]
            : t("norm.srcCatalog")
        : t("norm.manual");
    const changed = !sameSpelling(currentValue, baseValue);
    const label = `${targetProposal.tag} ${primary.ids.map((id) => positions.get(id)).join(", ")}`;

    return (
      <div className="norm-cell-wrap">
        <div className={`norm-cell-box ${pick.manual ? "is-manual" : changed ? "is-changed" : ""}`}>
          <input
            className="norm-cell-input"
            aria-label={label}
            value={currentValue}
            placeholder={isOrig ? t("norm.missingPlaceholder") : t("norm.noIntlPlaceholder")}
            onChange={(e) => setSlot(primary, slot, e.target.value, true)}
          />
          <span className={`norm-src-chip ${hit ? `is-${hit.kind}` : currentValue ? "is-manual" : ""}`}>
            {chipLabel} ▾
            <select
              aria-label={`${t("norm.source")}: ${label}`}
              value={currentValue}
              onChange={(e) => {
                const val = e.target.value;
                const matched = options.find((o) => o.value === val);
                if (!val) {
                  setSlot(primary, slot, "", isOrig ? true : false);
                } else if (matched?.kind === "cand") {
                  setSlot(primary, slot, val, false, matched.candIdx);
                } else if (matched) {
                  setSlot(primary, slot, val, false);
                } else {
                  setSlot(primary, slot, val, true);
                }
              }}
            >
              {!hit && currentValue && (
                <option value={currentValue}>
                  {t("norm.manual")} · {currentValue}
                </option>
              )}
              {options.map((o, idx) => (
                <option key={idx} value={o.value}>
                  {o.label} · {o.value}
                </option>
              ))}
              <option value="">{isOrig ? t("norm.emptyValue") : t("norm.noIntlValue")}</option>
            </select>
          </span>
        </div>
      </div>
    );
  }

  function renderNameRow(primary: Proposal) {
    const s = rowStates.get(primary.key)!;
    const pos =
      primary.tag === "ALBUM"
        ? t("norm.album")
        : primary.ids.map((id) => positions.get(id)).join(", ");
    const unusedEdition = !s.dec && !s.manual && !!s.edVal.trim() &&
      !sameSpelling(s.edVal, s.effectivePrimary) && !sameSpelling(s.edVal, s.effectiveIntl);
    const rowTone = unusedEdition ? "norm-attention" : s.needsCheck ? "is-check" : "";

    // Build unused reference names so nothing disappears silently
    const shown = new Set([s.effectivePrimary, s.effectiveIntl].filter(Boolean));
    const unused: { label: string; value: string; warn?: boolean }[] = [];
    if (intlActive && primary.current && !shown.has(primary.current)) {
      shown.add(primary.current);
      unused.push({
        label: t("norm.srcFile"),
        value: primary.current,
        warn: hasNonLatin(primary.current) !== hasNonLatin(s.effectivePrimary),
      });
    }
    if (s.edVal && !shown.has(s.edVal)) {
      shown.add(s.edVal);
      unused.push({ label: SOURCE_NAME[primary.online!.source], value: s.edVal });
    }

    const statusBadge = s.pendingWarn ? (
      <Badge tone="warn">
        {t(primary.online?.alignment === "duration_conflict" ? "norm.durationWarning" : "norm.versionWarning")}
      </Badge>
    ) : s.pendingReview ? (
      <Badge tone="warn">{t("norm.group.review")}</Badge>
    ) : s.lostScript ? (
      <Badge tone="warn">{t("norm.lostName")}</Badge>
    ) : s.manual ? (
      <Badge tone="accent">{t("norm.manual")}</Badge>
    ) : s.dec ? (
      <Badge tone="accent">{t(s.dec === "use" ? "norm.editionConfirmed" : "norm.localConfirmed")}</Badge>
    ) : s.changed ? (
      <Badge tone="ok">
        {s.effectiveIntl && !sameSpelling(s.effectiveIntl, s.variant?.current ?? "")
          ? t("norm.paired")
          : s.cls === "style" || isEditorialVariant(primary.current, s.effectivePrimary)
            ? t("norm.group.style")
            : !primary.current
              ? t("norm.group.missing")
              : t("norm.fromEdition")}
      </Badge>
    ) : (
      <span className="text-xs opacity-65">{t("norm.unchanged")}</span>
    );

    const actions = (
      <div className="flex flex-wrap gap-1">
        {(s.pendingWarn || s.pendingReview) && (
          <>
            <Button size="sm" onClick={() => decideRows([primary], "use")}>
              {t("norm.useEdition")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => decideRows([primary], "keep")}>
              {t("norm.keepCurrent")}
            </Button>
          </>
        )}
        {s.lostScript && (
          <Button size="sm" onClick={() => keepBoth([primary])}>
            {t("norm.keepBoth")}
          </Button>
        )}
        {s.manual && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              const next = { ...choices };
              delete next[primary.key];
              if (s.variant) delete next[s.variant.key];
              onChangeChoices(next, t("norm.restore"));
            }}
          >
            {t("norm.restore")}
          </Button>
        )}
        {s.dec && !s.manual && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => onDecide({ [primary.key]: undefined }, choices, t("norm.changeDecision"))}
          >
            {t("norm.changeDecision")}
          </Button>
        )}
      </div>
    );

    if (!intlActive) {
      // CLEAN 4-COLUMN MONOLINGUAL ROW — ZERO mention of _INTL!
      return (
        <div key={primary.key} className={`norm-ng-row ${rowTone}`} data-testid="name-review" data-tag={primary.tag}>
          <span className="norm-ng-num">{pos}</span>
          <div className="norm-mono-local">
            {primary.current ? (
              primary.current
            ) : (
              <span className="italic opacity-60">{t("norm.emptyInFile")}</span>
            )}
          </div>
          {renderSourceCell(primary, "o")}
          <div className="norm-ng-status">
            {statusBadge}
            {actions}
            {primary.online?.reasons && <MatchReasons reasons={primary.online.reasons} />}
          </div>
          {unused.length > 0 && (
            <div className="norm-ng-unused">
              {unused.map((u, idx) => (
                <span key={idx} className={u.warn ? "text-amber-700 dark:text-amber-300" : undefined}>
                  {u.label}:{" "}
                  {isEditorialVariant(u.value, s.effectivePrimary) ? (
                    <DiffText local={u.value} target={s.effectivePrimary} />
                  ) : (
                    u.value
                  )}
                </span>
              ))}
            </div>
          )}
        </div>
      );
    }

    // FULL 6-COLUMN BILINGUAL ROW
    const proj = projectExportName(s.effectivePrimary, s.effectiveIntl, intlModeStr, intlFmt);
    return (
      <div key={primary.key} className={`norm-ng-row ${rowTone}`} data-testid="name-review" data-tag={primary.tag}>
        <span className="norm-ng-num">{pos}</span>
        {renderSourceCell(primary, "o")}
        <button
          type="button"
          className="norm-swap-btn"
          title={t("norm.swapAction")}
          aria-label={t("norm.swapAction")}
          disabled={!s.variant || !s.effectiveIntl}
          onClick={() => swapRow(primary)}
        >
          <ArrowLeftRight size={14} aria-hidden />
        </button>
        {s.variant ? renderSourceCell(primary, "i") : <span className="text-xs opacity-50">—</span>}
        <div className="norm-ng-export">
          <strong>{proj.main || "—"}</strong>
          {proj.original && (
            <small>
              <code>{`${primary.tag}_ORIGINAL`}</code> {proj.original}
            </small>
          )}
          {proj.intl && (
            <small>
              <code>{`${primary.tag}_INTL`}</code> {proj.intl}
            </small>
          )}
        </div>
        <div className="norm-ng-status">
          {statusBadge}
          {actions}
          {(() => {
            const note = (
              s.variant?.intl?.candidates.find((c) => c.value === s.effectiveIntl) ??
              s.variant?.intl?.candidates.find((c) => c.note)
            )?.note;
            return note ? (
              <small className="text-amber-700 dark:text-amber-400">{tMsg(note)}</small>
            ) : null;
          })()}
        </div>
        {unused.length > 0 && (
          <div className="norm-ng-unused">
            {unused.map((u, idx) => (
              <span key={idx} className={u.warn ? "text-amber-700 dark:text-amber-300" : undefined}>
                {u.label}:{" "}
                {isEditorialVariant(u.value, s.effectivePrimary) ? (
                  <DiffText local={u.value} target={s.effectivePrimary} />
                ) : (
                  u.value
                )}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  }

  // Render an Artist credit row inside the unified Names grid (with inline EditCredit boundary panel!)
  function renderArtistCreditRow(group: Occurrence[]) {
    const first = group[0]!;
    const { key, current, base, edited } = first;
    const pending = !resolved(first);
    const missing = missingVariant(first);
    const tags = [...new Set(group.map((row) => row.base.tag))];
    const trackCount = new Set(group.map((row) => row.track)).size;
    const offersMap = groupedOffers.get(key);
    const groupOffers = offersMap ? [...offersMap.values()].flat() : [];
    const singleOffer =
      groupOffers.length > 0 && new Set(groupOffers.map((o) => o.value)).size === 1 ? groupOffers : undefined;
    const firstOffer = singleOffer?.[0];
    const offerVariants =
      singleOffer
        ?.map((o) => variantsByBase.get(`${o.tag}:${o.ids.join(",")}`))
        .filter((v): v is Proposal => !!v) ?? [];
    const offerVariant = offerVariants[0];
    const offerBasePick = firstOffer ? selection(firstOffer, choices) : undefined;
    const offerAltPick = offerVariant ? selection(offerVariant, choices) : undefined;
    const offerOverridden = firstOffer ? editionReview.overridden.has(firstOffer.key) : false;
    const isFillOffer = !!firstOffer && !firstOffer.replace;
    const roleLabel =
      tags.includes("ALBUMARTIST") && tags.includes("ARTIST")
        ? t("norm.rowSharedArtist")
        : tags.includes("ALBUMARTIST")
          ? t("norm.rowAlbumArtist")
          : t("norm.rowArtist");

    const useOffer = !edited && !offerOverridden && !isFillOffer && offerBasePick?.checked;
    const currentPrimary = useOffer ? offerBasePick.value : compose(current);
    const primaryStyle = sameSpelling(currentPrimary, base.original)
      ? isFillOffer ? "is-changed" : ""
      : useOffer && !offerBasePick.manual ? "is-changed" : "is-manual";
    const composedIntl = compose(current, current.international);
    const creditHasIntl = composedIntl !== compose(current);
    const pairedValue = paired.get(base.tag + first.track);
    const currentIntl = !edited && !offerOverridden && offerAltPick?.checked
      ? offerAltPick.value
      : creditHasIntl
        ? composedIntl
        : pairedValue ?? "";
    const unusedEdition = firstOffer && !isFillOffer && !edited && !offerOverridden &&
      !offerBasePick?.manual && !offerBasePick?.[keptArtist] && !sameSpelling(firstOffer.value, currentPrimary) &&
      !sameSpelling(firstOffer.value, currentIntl);
    const rowTone = unusedEdition ? "norm-attention" : pending || missing ? "is-check" : "";
    const inputPrimary = artistDrafts[key] ?? currentPrimary;

    const personEntries = people(group);
    const singlePerson = personEntries.length === 1 ? personEntries[0] : undefined;
    const singlePersonVariants = singlePerson
      ? artistReview.allVariants.find((v) => v.person.key === singlePerson.key)
      : undefined;

    const proj = projectExportName(currentPrimary, currentIntl, intlModeStr, intlFmt);

    const setArtistPrimary = (val: string) => {
      if (isFillOffer) {
        if (sameSpelling(val, base.original)) {
          if (edited) {
            onChangeCredits(
              updateCredits(creditRows, new Map(group.map((row) => [row.key, null]))),
              tags.join("/"),
            );
          }
          return;
        }
        const trimmed = val.trim();
        if (!trimmed) return;
        const selected = new Set(group.map((r) => r.key));
        onChangeCredits(
          confirmLayout(creditRows, selected, { names: [trimmed], joins: [] }, !!current.replace_plural),
          tags.join("/"),
        );
        return;
      }
      if (firstOffer && !offerOverridden && sameSpelling(val, firstOffer.value)) {
        const next = { ...choices };
        for (const o of singleOffer!) next[o.key] = { ...selection(o, choices), checked: true };
        onChangeChoices(next, tags.join("/"));
        return;
      }
      if (firstOffer && !offerOverridden && sameSpelling(val, base.original)) {
        const next = { ...choices };
        for (const o of singleOffer!) next[o.key] = { ...selection(o, choices), checked: false, [keptArtist]: true };
        for (const v of offerVariants) {
          if (sameSpelling(selection(v, choices).value, val)) {
            next[v.key] = { ...selection(v, choices), checked: false };
          }
        }
        onChangeChoices(next, tags.join("/"));
        return;
      }
      const trimmed = val.trim();
      if (!trimmed) return;
      const selected = new Set(group.map((r) => r.key));
      onChangeCredits(confirmLayout(creditRows, selected, { names: [trimmed], joins: [] }, !!current.replace_plural), tags.join("/"));
    };

    const setArtistIntlValue = (val: string) => {
      if (!edited && !isFillOffer && offerVariants.length > 0 && !offerOverridden && (offerBasePick?.checked || offerAltPick?.checked)) {
        const next = { ...choices };
        for (const v of offerVariants) {
          next[v.key] = {
            ...selection(v, {}),
            value: val,
            manual: true,
            checked: !!val.trim() && !sameSpelling(val, v.current),
            sourceId: sourceOf(v),
          };
        }
        onChangeChoices(next, `${tags[0]}_INTL`);
        return;
      }
      if (singlePerson) {
        onChangeCredits(setVariant(creditRows, singlePerson, val), `${tags[0]}_INTL`);
        return;
      }
      // Unconfirmed fill/single credit: confirm single-name layout with the chosen international value
      if (current.names.length === 1) {
        const selected = new Set(group.map((r) => r.key));
        const confirmed = confirmLayout(creditRows, selected, { names: [currentPrimary], joins: [] }, !!current.replace_plural);
        const updated = confirmed.map((c) =>
          group.some((r) => r.base.tag === c.tag && r.base.original === c.original)
            ? { ...c, international: [val] }
            : c,
        );
        onChangeCredits(updated, `${tags[0]}_INTL`);
      }
    };

    const swapArtist = () => {
      if (!currentIntl) return;
      if (firstOffer && !isFillOffer && !edited && offerVariants.length > 0 && !offerOverridden) {
        const next = { ...choices };
        const wantEditionPrimary = sameSpelling(currentIntl, firstOffer.value);
        for (const o of singleOffer!) {
          next[o.key] = {
            ...selection(o, {}),
            value: wantEditionPrimary ? o.value : currentIntl,
            manual: !wantEditionPrimary,
            checked: !sameSpelling(currentIntl, o.current),
            sourceId: sourceOf(o),
          };
        }
        for (const v of offerVariants) {
          next[v.key] = {
            ...selection(v, {}),
            value: currentPrimary,
            manual: true,
            checked: !sameSpelling(currentPrimary, v.current),
            sourceId: sourceOf(v),
          };
        }
        onChangeChoices(next, t("norm.swapAction"));
        return;
      }
      // Keep the verified fill as the base. Swap only the selected occurrences.
      const updated = updateCredits(creditRows, new Map(group.map((row) => [
        row.key,
        { names: [currentIntl], joins: [], international: [currentPrimary], replace_plural: row.current.replace_plural },
      ])));
      onChangeCredits(updated, t("norm.swapAction"));
    };

    const edVal = firstOffer?.value ?? "";
    const options: { label: string; value: string }[] = [
      { label: isFillOffer ? SOURCE_NAME[firstOffer!.online!.source] : t("norm.srcFile"), value: base.original },
    ];
    if (edVal && !options.some((o) => o.value === edVal)) {
      options.push({ label: SOURCE_NAME[firstOffer!.online!.source], value: edVal });
    }
    for (const c of singlePersonVariants?.choices ?? []) {
      if (!options.some((o) => o.value === c.value)) options.push({ label: chipText(c), value: c.value });
    }

    const rowLabel = (row: Occurrence) => `${row.base.tag} · ${trackNames.get(row.track) ?? row.track}`;

    const boundaryEditor = openCredit === key && (
      <div className="norm-ng-span">
        <EditCredit
          key={currentPrimary}
          primary={currentPrimary}
          group={group}
          label={rowLabel}
          onCancel={() => setEditingCredit()}
          previewVariants={intlActive ? (layout) =>
            useOffer && currentIntl && layout.names.length === 1 && layout.names[0] === currentPrimary
              ? [currentIntl] : layoutVariants(first, layout, known) : undefined}
          onConfirm={(selected, layout, replace, international) => {
            // Keeping a paired edition as one artist must preserve both spellings
            // and the edition source instead of replacing it with a manual credit.
            const keepPair = useOffer && currentIntl && !replace && layout.names.length === 1 &&
              layout.names[0] === currentPrimary && (!international || international[0] === currentIntl);
            if (!keepPair) onChangeCredits(confirmLayout(creditRows, selected, layout, replace, international), t("credits.title"));
            setEditingCredit();
          }}
        />
      </div>
    );

    const isPaired = group.some(row => paired.has(row.base.tag + row.track));
    const statusControls = (
      <div className="norm-ng-status">
        <Badge tone={pending || missing ? "warn" : isPaired || edited || offerBasePick?.checked ? "ok" : undefined}>
          {t(missing ? "credits.missing" : pending ? "credits.pending" : isPaired ? "norm.paired" : edited || offerBasePick?.checked ? "norm.namesConfirmed" : "norm.unchanged")}
        </Badge>
        <div className="flex flex-wrap gap-1">
          <Button
            size="sm"
            variant="ghost"
            icon={Split}
            data-testid="credit-edit"
            disabled={!!openCredit && openCredit !== key}
            onClick={(event) => {
              opener.current = event.currentTarget;
              setEditingCredit(openCredit === key ? undefined : key);
            }}
          >
            {t(pending ? "credits.review" : "norm.boundaries")}
          </Button>
          {edited && (
            <Button
              size="sm"
              variant="ghost"
              disabled={!!openCredit}
              onClick={() => {
                setArtistDrafts((prev) => {
                  if (!(key in prev)) return prev;
                  const next = { ...prev };
                  delete next[key];
                  return next;
                });
                onChangeCredits(
                  updateCredits(creditRows, new Map(group.map((row) => [row.key, null]))),
                  t("credits.reset"),
                );
              }}
            >
              {t("credits.reset")}
            </Button>
          )}
        </div>
        <small className="opacity-75">
          {tags.join(" · ")} · {t("count.track", { n: trackCount })}
        </small>
      </div>
    );

    const primaryInputBox = current.names.length > 1 ? (
      <div className="norm-cell-wrap">
        <div className="norm-artist-result">{currentPrimary}</div>
        <Names names={current.names} />
      </div>
    ) : (
      <div className="norm-cell-wrap">
        <div className={`norm-cell-box ${primaryStyle}`}>
          <input
            className="norm-cell-input"
            aria-label={`${tags.join(" ")} ${base.original}`}
            value={inputPrimary}
            onFocus={() => {
              beforeArtistInput.current = { choices, credits };
            }}
            disabled={!!openCredit}
            onChange={(e) => {
              const nextVal = e.target.value;
              setArtistDrafts((prev) => ({ ...prev, [key]: nextVal }));
              if (nextVal.trim()) {
                setArtistPrimary(nextVal);
              } else if (beforeArtistInput.current) {
                // A blank draft must never leave the last typed character in the preview.
                const before = beforeArtistInput.current;
                onChangeChoices(before.choices, tags.join("/"), before.credits);
              }
            }}
            onBlur={() => {
              beforeArtistInput.current = null;
              setArtistDrafts((prev) => {
                if (!(key in prev)) return prev;
                const next = { ...prev };
                delete next[key];
                return next;
              });
            }}
          />
          {current.names.length === 1 && (
            <span
              className={`norm-src-chip ${
                sameSpelling(currentPrimary, edVal) && edVal
                  ? "is-ed"
                  : sameSpelling(currentPrimary, base.original)
                    ? "is-file"
                    : "is-manual"
              }`}
            >
              {sameSpelling(currentPrimary, edVal) && edVal
                ? SOURCE_NAME[firstOffer!.online!.source]
                : sameSpelling(currentPrimary, base.original)
                  ? t("norm.srcFile")
                  : t("norm.manual")}{" "}
              ▾
              <select
                aria-label={`${t("norm.source")}: ${tags[0]}`}
                value={currentPrimary}
                disabled={!!openCredit}
                onChange={(e) => {
                  setArtistDrafts((prev) => {
                    if (!(key in prev)) return prev;
                    const next = { ...prev };
                    delete next[key];
                    return next;
                  });
                  setArtistPrimary(e.target.value);
                }}
              >
                {!options.some((o) => o.value === currentPrimary) && (
                  <option value={currentPrimary}>
                    {t("norm.manual")} · {currentPrimary}
                  </option>
                )}
                {options.map((o, idx) => (
                  <option key={idx} value={o.value}>
                    {o.label} · {o.value}
                  </option>
                ))}
              </select>
            </span>
          )}
        </div>
      </div>
    );

    const linked = (links.get(first) ?? []).filter(({ optional }) => !optional || showAliases || current.names.length === 1);
    const intlInputBox = linked.length || current.names.length > 1 ? (
      <div className="norm-cell-wrap">
        <div className="norm-artist-result">{currentIntl || (missing ? t("credits.missing") : t("credits.sameOriginal"))}</div>
        <div className="flex flex-wrap gap-2">
          {missing && <Button size="sm" disabled={!!openCredit} onClick={() => {
            const changes = new Map(group.map((row) => [row.key, { ...row.current,
              international: row.current.names.map((name, i) => row.current.international[i]?.trim() || (hasNonLatin(name) ? name : "")),
            }]));
            onChangeCredits(updateCredits(creditRows, changes), t("credits.fallback"));
          }}>{t("credits.fallback")}</Button>}
          {linked.map(({ person, optional }) => (
            <button type="button" className="link text-xs" key={person.key} disabled={!!openCredit}
              aria-label={t("credits.editVariant", { name: person.name })}
              onClick={() => {
                if (optional) setShowAliases(true);
                requestAnimationFrame(() => {
                  const input = variantInputs.current.get(person.key);
                  input?.focus({ preventScroll: true });
                  input?.scrollIntoView({ block: "center" });
                });
              }}>
              ↑ {person.name}
            </button>
          ))}
        </div>
      </div>
    ) : (
      <div className="norm-cell-wrap">
        <div className={`norm-cell-box ${offerAltPick?.manual && !edited ? "is-manual" : currentIntl ? "is-changed" : ""}`}>
          <input
            className="norm-cell-input"
            data-testid="credit-variant"
            aria-label={t("intlReview.resultFor", { name: currentPrimary })}
            value={currentIntl}
            placeholder={t("norm.noIntlPlaceholder")}
            disabled={!!openCredit || current.names.length > 1}
            onChange={(e) => setArtistIntlValue(e.target.value)}
          />
          {current.names.length === 1 && (
            <span className={`norm-src-chip ${currentIntl ? "is-cand" : ""}`}>
              {!currentIntl
                ? t("norm.srcPick")
                : sameSpelling(currentIntl, base.original)
                  ? t("norm.srcFile")
                  : t("norm.manual")}{" "}
              ▾
              <select
                aria-label={`${t("norm.source")}: ${tags[0]}_INTL`}
                value={currentIntl}
                disabled={!!openCredit}
                onChange={(e) => setArtistIntlValue(e.target.value)}
              >
                {options.map((o, idx) => (
                  <option key={idx} value={o.value}>
                    {o.label} · {o.value}
                  </option>
                ))}
                <option value="">{t("norm.noIntlValue")}</option>
              </select>
            </span>
          )}
        </div>
        {singlePersonVariants && singlePersonVariants.choices.length > 1 && !currentIntl && (
          <div className="flex flex-wrap gap-1 pt-1">
            {singlePersonVariants.choices.map((c) => (
              <Button key={c.value} size="sm" variant="ghost" onClick={() => setArtistIntlValue(c.value)}>
                {c.value}
              </Button>
            ))}
          </div>
        )}
      </div>
    );

    const pluralWarn = base.plural.length > 0 &&
      (base.plural_conflict || (edited && current.names.join("\0") !== base.plural.join("\0"))) &&
      !current.replace_plural && (
        <div className="norm-ng-span">
          <Alert tone="warn">
            {t("credits.pluralConflict")} · {base.plural.join(" / ")}
          </Alert>
        </div>
      );

    if (!intlActive) {
      return (
        <div key={key} className={`norm-ng-row ${rowTone}`} data-testid="album-credit" data-original={base.original}>
          <span className="norm-ng-num">{roleLabel}</span>
          <div className="norm-mono-local">{base.source_text || base.original}</div>
          {primaryInputBox}
          {statusControls}
          {edVal && !sameSpelling(edVal, currentPrimary) && (
            <div className="norm-ng-unused">
              <span>
                {SOURCE_NAME[firstOffer!.online!.source]}:{" "}
                {isEditorialVariant(base.original, edVal) ? <DiffText local={base.original} target={edVal} /> : edVal}
              </span>
            </div>
          )}
          {pluralWarn}
          {boundaryEditor}
        </div>
      );
    }

    return (
      <div key={key} className={`norm-ng-row ${rowTone}`} data-testid="album-credit" data-original={base.original}>
        <span className="norm-ng-num">{roleLabel}</span>
        {primaryInputBox}
        <button
          type="button"
          className="norm-swap-btn"
          title={t("norm.swapAction")}
          aria-label={t("norm.swapAction")}
          disabled={!currentIntl || !!openCredit || current.names.length > 1 || linked.some(({ person }) => person.positions.some(({ row }) => row.current.names.length > 1))}
          onClick={swapArtist}
        >
          <ArrowLeftRight size={14} aria-hidden />
        </button>
        {intlInputBox}
        <div className="norm-ng-export">
          <strong>{proj.main || "—"}</strong>
          {proj.original && (
            <small>
              <code>{`${tags[0]}_ORIGINAL`}</code> {proj.original}
            </small>
          )}
          {proj.intl && (
            <small>
              <code>{`${tags[0]}_INTL`}</code> {proj.intl}
            </small>
          )}
        </div>
        {statusControls}
        {pluralWarn}
        {boundaryEditor}
      </div>
    );
  }

  const filterMatches = (p: Proposal) => {
    const s = rowStates.get(p.key)!;
    if (filter === "check") return s.needsCheck;
    if (filter === "changed") return s.changed;
    if (filter === "manual") return s.manual;
    return true;
  };

  const visibleAlbums = albumPrimaries.filter(filterMatches);
  const visibleTracks = trackPrimaries.filter(filterMatches);

  const sectionRuleControl = (sec: NameScope) =>
    remote && (
      <label className="norm-sec-rule">
        <span className="text-xs opacity-75">{t("norm.sectionRule")}</span>
        <select
          className="select select-xs"
          aria-label={t(`norm.sectionRuleFor.${sec}`)}
          data-testid={`norm-scope-${sec}`}
          value={scope[sec] ?? ""}
          onChange={(e) => onScopeChange(sec, (e.target.value || undefined) as NameMode | undefined)}
        >
          <option value="">{t("norm.sameAsAlbum")}</option>
          {modes.map((m) => (
            <option key={m} value={m}>
              {t(`norm.modeShort.${m}`)}
            </option>
          ))}
        </select>
      </label>
    );

  // A translation belongs to the identity across the album. Filtering only controls visibility.
  const visibleRows = new Set(visibleCredits.flatMap(({ group }) => group));
  const translations = intlActive ? artistReview.allVariants.flatMap(({ person: identity, choices: candidates }) => {
    const positions = identity.positions.filter(({ row }) => !replacedCredits.has(row.base.tag + row.track));
    if (!positions.some(({ row }) => visibleRows.has(row))) return [];
    const person = { ...identity, positions };
    const inGroup = person.positions.some(({ row }) => row.current.names.length > 1);
    if (person.ambiguous && !inGroup) return [];
    const aliases = !hasNonLatin(person.name) && !candidates.length;
    if (aliases && !inGroup) return [];
    const values = person.positions.map(({ row, index }) => effectiveVariant(row, index, soloVariants));
    const distinct = new Set(values.filter(Boolean));
    const value = distinct.size === 1 ? [...distinct][0]! : "";
    const partial = !!value && values.some((text) => text !== value);
    const tracks = new Set(person.positions.map(({ row }) => row.track));
    return [{ person, candidates, value, partial, count: tracks.size, optional: aliases && !value }];
  }) : [];
  const members = translations.filter(({ optional }) => !optional || showAliases);
  const links = new Map<Occurrence, typeof members>();
  for (const member of translations) {
    for (const { row } of member.person.positions) {
      const entries = links.get(row) ?? [];
      entries.push(member);
      links.set(row, entries);
    }
  }

  return (
    <fieldset disabled={disabled} className="min-w-0 space-y-3" data-testid="norm-names-review">
      {/* Top Mode & Context Bar */}
      <div className="flex flex-wrap items-center gap-2">
        {remote && (
          <Segmented buttons size="sm" label={t("norm.modeHeading")} value={activeMode} onChange={onModeChange}
            items={modes.map((value) => ({ value, label: t(`norm.modeShort.${value}`), testId: `norm-mode-${value}` }))} />
        )}
        {hasPairedScript && (
          <Button size="sm" icon={ArrowLeftRight} variant={swapAll ? "primary" : "secondary"} data-testid="norm-swap-all" onClick={onSwapAll}>
            {t("norm.swapAll")}
          </Button>
        )}
        {intlActive && destinations.length > 1 && (
          <label className="ml-auto flex items-center gap-2 text-xs">
            <span className="opacity-75">{t("norm.previewDest")}</span>
            <select
              className="select select-xs"
              value={destIdx}
              onChange={(e) => setDestIdx(Number(e.target.value))}
            >
              {destinations.map((d, i) => (
                <option key={i} value={i}>
                  {d.profile} · {t.msg(d.label)}
                </option>
              ))}
            </select>
          </label>
        )}
        {!intlActive && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            data-testid="norm-enable-intl"
            onClick={() => onToggleForceIntl(true)}
          >
            {t("norm.variantsOff")}
          </Button>
        )}
        {intlActive && forceIntl && (
          <Button
            size="sm"
            variant="ghost"
            data-testid="norm-disable-intl"
            onClick={() => onToggleForceIntl(false)}
          >
            {t("norm.hideVariants")}
          </Button>
        )}
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1" role="group" aria-label={t("norm.filter")}>
          {(
            [
              ["all", t("norm.filterAll", { n: allNamePrimaries.length + creditGroups.length })],
              ["check", t("norm.filterCheck", { n: checkCount })],
              ["changed", t("norm.filterChanged", { n: changedCount })],
              ...(manualCount ? ([["manual", t("norm.filterManual", { n: manualCount })]] as const) : []),
            ] as const
          ).map(([k, lbl]) => (
            <FilterChip key={k} active={filter === k} data-testid={`norm-filter-${k}`} onClick={() => setFilter(k)}>
              {lbl}
            </FilterChip>
          ))}
        </div>
      </div>

      {/* Contextual Banners */}
      {pendingDecisionRows.length > 1 && (
        <Alert tone="warn" data-testid="norm-bulk-pending">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("norm.pendingBulk", { n: pendingDecisionRows.length })}</span>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => decideRows(pendingDecisionRows, "use")}>
                {t("norm.useEditionAll")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => decideRows(pendingDecisionRows, "keep")}>
                {t("norm.keepCurrentAll")}
              </Button>
            </div>
          </div>
        </Alert>
      )}

      {lostScriptRows.length > 1 && (
        <Alert tone="warn">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("norm.lostBulk", { n: lostScriptRows.length })}</span>
            <Button size="sm" onClick={() => keepBoth(lostScriptRows)}>
              {t("norm.keepBoth")}
            </Button>
          </div>
        </Alert>
      )}

      {bareNativeCount > 0 && (
        <Alert tone="info" data-testid="norm-sibling-banner">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("norm.siblingPrompt", { n: bareNativeCount })}</span>
            <Button size="sm" icon={Globe} data-testid="norm-sibling-btn" onClick={onSiblingLookup}>
              {t("norm.siblingSearch")}
            </Button>
          </div>
        </Alert>
      )}

      {(invertedRows.length > 0 || invertedArtistRows.length > 0) && isIntlPrimaryMode(intlModeStr) && (
        <Alert tone="warn" data-testid="norm-inversion-alert">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("norm.inversionWarning", { n: invertedRows.length + (invertedArtistRows.length ? 1 : 0) })}</span>
            <Button size="sm" variant="primary" data-testid="norm-fix-inversion" onClick={fixInversions}>
              {t("norm.fixInversion")}
            </Button>
          </div>
        </Alert>
      )}

      {translations.length > 0 && (
        <section className="norm-ng-split-members rounded-panel" data-testid="artist-translations">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong className="text-sm">{t("credits.variants")}</strong>
            {translations.some(({ optional }) => optional) && (
              <label className="flex items-center gap-2 text-xs">
                <input type="checkbox" checked={showAliases} onChange={(e) => setShowAliases(e.target.checked)} />
                {t("credits.aliases")}
              </label>
            )}
          </div>
          {members.length > 0 && <p className="text-xs opacity-80">{t("credits.variantScope")}</p>}
          {members.map(({ person, candidates, value, partial, count }) => {
            const first = person.positions[0]!.row;
            const update = (text: string) => onChangeCredits(setVariant(creditRows, person, text), person.name);
            return (
              <div key={person.key} className="grid items-center gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
                <div className="text-sm wrap-anywhere">
                  {person.name}
                  <small className="block opacity-75">
                    {person.ambiguous ? first.base.tag + " · " + trackNames.get(first.track) : t("count.track", { n: count })}
                  </small>
                </div>
                <div className="min-w-0 space-y-1">
                  <input
                    ref={(el) => {
                      if (el) variantInputs.current.set(person.key, el);
                      else variantInputs.current.delete(person.key);
                    }}
                    className="input w-full"
                    data-testid="credit-variant"
                    aria-label={t("intlReview.resultFor", { name: person.name })}
                    value={value}
                    disabled={!!openCredit}
                    placeholder={t("credits.fallback")}
                    onChange={(e) => update(e.target.value)}
                  />
                  <div className="flex flex-wrap gap-2 text-xs">
                    {partial && (
                      <button type="button" className="link" disabled={!!openCredit} onClick={() => update(value)}>
                        {t("credits.reuse")}
                      </button>
                    )}
                    {candidates.map((c) => (
                      <button key={c.value} type="button" className="link" disabled={!!openCredit}
                        onClick={() => onChangeCredits(
                          setVariant(creditRows, person, c.value, (row) => artistReview.available(row, person.name)
                            .find((item) => item.value === c.value && item.source === c.source)?.proposal_id),
                          person.name,
                        )}>
                        {c.value} · <SourceChip c={c} />
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            );
          })}
        </section>
      )}

      {/* Unified Adaptive Grid */}
      <div className={`norm-ng ${intlActive ? "is-intl" : "is-mono"}`} data-mode={intlActive ? "intl" : "mono"}>
        {intlActive ? (
          <div className="norm-ng-row norm-ng-head">
            <span>#</span>
            <span>
              <strong>{t("norm.originalName")}</strong>
              <small>{["TITLE", "ARTIST", "ALBUM"].join(" · ")}</small>
            </span>
            <span />
            <span>
              <strong>{t("norm.intlName")}</strong>
              <small>{"*_INTL"}</small>
            </span>
            <span>
              <strong>{t("norm.inExportedFile")}</strong>
              <small>{activeDest ? `${activeDest.profile} · ${t.msg(activeDest.label)}` : t("common.workspace")}</small>
            </span>
            <span>
              <strong>{t("norm.statusCol")}</strong>
            </span>
          </div>
        ) : (
          <div className="norm-ng-row norm-ng-head">
            <span>#</span>
            <span>
              <strong>{t("norm.inFile")}</strong>
            </span>
            <span>
              <strong>{t("norm.finalValue")}</strong>
            </span>
            <span>
              <strong>{t("norm.statusCol")}</strong>
            </span>
          </div>
        )}

        {/* Section 1: Artists */}
        {(visibleCredits.length > 0 || showOffers) && (
          <>
            <div className="norm-ng-sec" data-testid="album-artists">
              <span>
                {t("norm.artists")} <small className="inline opacity-70">({visibleCredits.length})</small>
              </span>
              {sectionRuleControl("artist")}
            </div>
            {creditsQuery.isPending && (
              <div className="p-3">
                <Spinner />
              </div>
            )}
            {showOffers && (
              <div className="px-3">
                <ArtistOffers review={editionReview} groups={missingArtistOffers} trackNames={trackNames} />
              </div>
            )}
            {visibleCredits.map(({ group }) => renderArtistCreditRow(group))}
          </>
        )}

        {/* Section 2: Album */}
        {visibleAlbums.length > 0 && (
          <>
            <div className="norm-ng-sec">
              <span>{t("norm.album")}</span>
              {sectionRuleControl("album")}
            </div>
            {visibleAlbums.map(renderNameRow)}
          </>
        )}

        {/* Section 3: Tracks */}
        {visibleTracks.length > 0 && (
          <>
            <div className="norm-ng-sec">
              <span>
                {t("norm.tracks")} <small className="inline opacity-70">({visibleTracks.length})</small>
              </span>
              {sectionRuleControl("title")}
            </div>
            {visibleTracks.map(renderNameRow)}
          </>
        )}

        {!visibleAlbums.length && !visibleTracks.length && !visibleCredits.length && !showOffers && filter !== "all" && (
          <p className="p-4 text-center text-sm opacity-75" role="status">
            {t("norm.empty")}
          </p>
        )}
      </div>
    </fieldset>
  );
}
