import { useReviewExit } from "../../hooks/useReviewExit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Undo2 } from "lucide-react";
import { useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import { api } from "../../api/client";
import type { AlbumContext, Decision, NameMode, NameScope, RuleMode } from "../../api/normalization";
import type { AlbumTracks, ReviewCommit } from "../../api/types";
import { applyHistoryResult } from "../../hooks/useHistory";
import { refreshAfterHistory } from "../../api/historyQueue";
import { fmtSize, useT } from "../../i18n";
import { albumTitle } from "../../lib";
import { Cover } from "../Cover";
import { CoverReview } from "../CoverReview";
import type { Parts } from "../reviewDraft";
import { Alert } from "../ui/Alert";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { EditionPreparation, useEditionData } from "./EditionPreparation";
import { GenreReview, ReviewSources } from "./GenreReview";
import { FieldReview } from "./FieldReview";
import { Identify, requiredOnlineTags, shouldConfirmLocal } from "./Identify";
import { LocalConfirmation, ProviderIssues } from "./ReviewAlerts";
import { RuleBaseline } from "./RuleBaseline";
import { lookup as tagValues } from "../../grid/tags";
import { MatrixReview, ruleImpact } from "./MatrixReview";
import { NamesReview } from "./NamesReview";
import { type Choices, compile, propose, selection, withNameEditors } from "./decisions";
import { creditOverrides, pairSoloCredits, selectedCredits } from "./ArtistOffers";
import { applyNameMode, hasStoredOriginalTags, isIntlContext, isPendingNameProposal, recommendedMode } from "./nameMode";
import { useSectionUndo } from "./useSectionUndo";
import { guideStages, normalizeDraftStep, stageIndex } from "./stages";
import "./normalize.css";
import { Loading } from "../ui/QueryState";

const stages = guideStages.map(([, label]) => label);
const SUMMARY_STEP = stages.length - 1; // 3

interface Draft {
  split_edition?: Decision["split_edition"];
  genres?: Decision["genres"];
  format: 1;
  step: number;
  local_confirmed?: boolean;
  reference: string;
  store?: string;
  choices: Choices;
  credits: CreditEdit[];
  visited: number[];
  reviewNames?: boolean;
  cover?: ReviewCommit["cover"];
  mode?: NameMode;
  scope?: Partial<Record<NameScope, NameMode>>;
  swap_all?: boolean;
  force_intl?: boolean;
  sibling_lookup?: boolean;
  decisions?: Record<string, "use" | "keep">;
  stale_confirmed?: string[];
}

interface Props {
  data: AlbumTracks;
  nextId?: number;
  close: () => void;
  start?: string;
  onRules?: () => void;
}

function restore(ctx: AlbumContext, start?: string): Draft {
  const requested = stageIndex(start);
  const fallback: Draft = {
    format: 1,
    step: ctx.rule_preview?.plan.tracks.length ? -1 : 0,
    reference: ctx.saved_release ?? "none",
    choices: {},
    credits: [],
    visited: [],
    scope: {},
    decisions: {},
  };
  if (ctx.draft) {
    try {
      const value = JSON.parse(ctx.draft.decisions) as Draft;
      if (
        value.format === 1 &&
        Number.isInteger(value.step) &&
        value.step >= -1 &&
        value.step <= 5 &&
        typeof value.reference === "string" &&
        Array.isArray(value.credits) &&
        Array.isArray(value.visited) &&
        value.choices
      ) {
        const isLegacy = value.mode === undefined && (value.step > SUMMARY_STEP || value.visited.some((v) => v > SUMMARY_STEP));
        const mappedStep = normalizeDraftStep(value.step, isLegacy);
        const mappedVisited = [...new Set(value.visited.map((v) => normalizeDraftStep(v, isLegacy)))];
        const reached = new Set([...mappedVisited, ...(mappedStep >= 0 ? [mappedStep] : [])]);
        const targetStep = requested >= 0 && reached.has(requested) ? requested : mappedStep;
        return {
          ...fallback,
          ...value,
          step: targetStep,
          visited: targetStep !== mappedStep && mappedStep >= 0 ? [...new Set([...mappedVisited, mappedStep])] : mappedVisited,
        };
      }
    } catch {
      /* Incompatible drafts can be discarded. */
    }
  }
  return fallback;
}

const keep = {
  staleTime: Infinity,
  gcTime: 0,
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
} as const;

export function Normalization(props: Props) {
  const t = useT(),
    id = props.data.album.id;
  const context = useQuery({ queryKey: ["normalize-context", id], queryFn: () => api.normalization(id), ...keep });
  if (!context.data)
    return (
      <Dialog
        open
        size="md"
        title={t("norm.title")}
        onClose={props.close}
        footer={<Button onClick={props.close}>{t("common.close")}</Button>}
      >
        {context.error ? <Alert tone="error">{context.error.message}</Alert> : <Spinner />}
      </Dialog>
    );
  return <Session {...props} context={context.data} />;
}

function Session({ data: input, nextId, close, context, start, onRules }: Props & { context: AlbumContext }) {
  const t = useT(),
    qc = useQueryClient(),
    navigate = useNavigate();
  const id = input.album.id;
  // Freeze the input for this session. A background refetch must not silently rebase a decision.
  const [base] = useState(context);
  const [source] = useState(input);
  const hasRules = !!base.rule_preview?.plan.tracks.length;
  const [includeRules, setIncludeRules] = useState<RuleMode>(() =>
    !!base.rule_preview && (base.draft ? base.draft.include_rules ?? false : hasRules),
  );
  const pendingMode = useRef<RuleMode>(false);
  const preview = includeRules === "keep" ? base.rule_preview?.retained : base.rule_preview;
  const ctx: AlbumContext = includeRules && preview ? { ...base, ...preview } : base;
  const data = includeRules
    ? {
        ...source,
        tracks: source.tracks.map((track) => {
          const tags = ctx.tags[track.id] ?? track.tags;
          const disc = parseInt(tagValues(tags, "DISCNUMBER")?.[0] ?? "", 10);
          return { ...track, tags, disc: Number.isFinite(disc) ? disc : track.disc };
        }),
      }
    : source;
  const ruleCount =
    includeRules && preview
      ? preview.plan.tracks.reduce((n, track) => n + track.tags.length + Number(!!track.pictures), 0)
      : 0;
  const [draft, setDraft] = useState(() => restore(ctx, start));
  const [version, setVersion] = useState(ctx.version);
  const [saved, setSaved] = useState(!!ctx.draft);
  const [dirty, setDirty] = useState(false);
  const [invalid, setInvalid] = useState(
    !!ctx.draft &&
      ctx.review_revision !== ctx.draft.revision &&
      (!ctx.decision_revision || ctx.decision_revision !== ctx.draft.decision_revision),
  );
  const [prompt, setModal] = useState<
    "prepare" | "baseline" | "local" | "change" | "close" | "apply" | "restart" | null
  >(null);
  const [search, setSearch] = useState<{ term: string; fresh: boolean; attempt: number }>();
  const [selected, setSelected] = useState(draft.reference);
  const [editing, setEditing] = useState(false);
  const [parts, setParts] = useState<Parts>({});
  const [art, setArt] = useState(false);
  const [expired, setExpired] = useState<string>();
  const [revision, setRevision] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const [namesFilter, setNamesFilter] = useState<"all" | "check" | "changed" | "manual">(start === "artists" ? "check" : "all");
  const root = useRef<HTMLDivElement>(null);
  const { step, reference, choices } = draft;
  const remote = reference !== "none";
  const required = ctx.schema.required.filter((key) => ctx.online_fillable?.includes(key));
  const localFields = requiredOnlineTags(data, required);
  const update = (patch: Partial<Draft>) => {
    setDraft((prev) => ({ ...prev, ...patch, visited: prev.visited.filter((i) => i < prev.step) }));
    setDirty(true);
  };
  const lookup = useQuery({
    queryKey: ["normalize-search", id, ctx.review_revision, search, refresh],
    queryFn: ({ signal }) => api.onlineFill(id, search?.term ?? "", "none", "validate", includeRules, signal, { refresh: search?.fresh }),
    enabled: search !== undefined && !revision,
    ...keep,
  });
  const found = lookup.data;
  const selectedStore = selected.startsWith("itunes:")
    ? found?.release_candidates.find((candidate) => candidate.id === selected)?.store || (selected === reference ? draft.store : undefined)
    : undefined;
  const editionChanged = selected !== reference || selectedStore !== draft.store;
  const editionRequest = {
    store: draft.store,
    id,
    revision: ctx.review_revision,
    includeRules,
    refresh,
    siblingLookup: !!draft.sibling_lookup,
    found,
  };
  const { fill, names, artists } = useEditionData(editionRequest, reference, step >= 0 && remote && !revision && !invalid);
  const album = fill.data;
  const lang = names.data?.chosen === reference ? names.data : undefined;
  const active = album?.chosen === reference ? album : undefined;
  // Keep old single-field draft choices reviewable until explicitly cleared.
  const legacyGenre = Object.keys(choices).some(k => k.startsWith("GENRE:") && choices[k]?.checked);
  const genreReview = !legacyGenre && [...ctx.schema.required, ...ctx.schema.recommended].includes("GENRE");
  const allProposals = withNameEditors(ctx, data.tracks, propose(ctx, data.tracks, active, lang), lang)
    .filter(p => !genreReview || p.tag !== "GENRE");
  const availableCredits = (edits: CreditEdit[], fills: CreditEdit[]) => {
    const supplied = new Set(fills.flatMap((c) => c.track_ids.map((tid) => JSON.stringify([c.tag, tid, c.original]))));
    return edits.flatMap((c) => {
      const track_ids = c.track_ids.filter(
        (tid) =>
          tagValues(ctx.tags[tid] ?? {}, c.tag)?.[c.index] === c.original ||
          supplied.has(JSON.stringify([c.tag, tid, c.original])),
      );
      return track_ids.length ? [{ ...c, track_ids }] : [];
    });
  };
  const retainedCredits = creditOverrides(draft.credits, artists.data?.credits ?? [], allProposals, choices);
  const credits = availableCredits(retainedCredits, selectedCredits(allProposals, choices));
  const overridden = new Set(
    allProposals
      .filter(
        (p) =>
          p.scope === "artist" &&
          (p.replace || !!p.intl) &&
          credits.some((c) => c.tag === (p.intl ? p.intl.tag : p.tag) && c.track_ids.some((tid) => p.ids.includes(tid))),
      )
      .map((p) => p.key),
  );
  const proposals = allProposals.filter((p) => !overridden.has(p.key));
  const section = useSectionUndo(step, draft, allProposals, update);
  const cover = parts.cover?.cover ?? draft.cover;
  const intlActive = isIntlContext(ctx, data.tracks, allProposals, choices, !!draft.force_intl);
  const needsConfirmation =
    !invalid && !revision && (dirty || editing || cover?.candidate_id !== draft.cover?.candidate_id || editionChanged);
  const exit = useReviewExit(needsConfirmation, "normalize", close);
  const modal = exit.pending ? "close" : prompt;
  const cancelModal = () => (exit.pending ? exit.stay() : setModal(null));
  const coverExpired = !!cover && cover.candidate_id === expired;
  const state: Draft = {
    ...draft,
    credits: retainedCredits,
    cover,
    choices: {
      ...Object.fromEntries(proposals.filter((p) => p.selected).map((p) => [p.key, selection(p, {})])),
      ...choices,
    },
  };
  const changes = compile(proposals, choices);
  const split = draft.split_edition ?? ctx.edition_split;
  const splitBlocked = [...changes.edits, ...changes.local_edits, ...changes.intl_edits]
    .some(edit => ["ALBUM", "ALBUM_INTL", "EDITION"].includes(edit.tag));
  const splitConflict = !!draft.split_edition && (splitBlocked ||
    draft.split_edition.album !== ctx.edition_split?.album || draft.split_edition.edition !== ctx.edition_split?.edition);
  const pairingArtists = (draft.scope?.artist ?? draft.mode) === "pair" && !!active;
  const paired = pairingArtists
    ? pairSoloCredits(ctx, artists.data?.credits ?? [], credits, proposals, choices)
    : [];
  changes.intl_edits.push(...paired);
  const body: Decision = {
    ...changes,
    split_edition: draft.split_edition,
    genres: draft.genres,
    include_rules: includeRules,
    revision: ctx.review_revision,
    release: remote ? reference : null,
    save_identity: draft.visited.includes(0) && reference !== (ctx.saved_release ?? "none"),
    draft_version: version,
    credit_edits: credits,
    cover,
  };
  const total =
    ruleCount +
    changes.edits.length +
    changes.local_edits.length +
    (draft.split_edition ? 2 : 0) +
    Number(!!draft.genres) +
    changes.intl_edits.length +
    credits.length +
    Number(!!cover) +
    Number(body.save_identity);
  const stale = [found, album, names.data, parts.cover].some(
    (p) => p?.review_revision && p.review_revision !== ctx.review_revision,
  );
  const unavailable = remote && !active && !fill.isFetching;
  const unresolved = Object.keys(choices).filter(
    (k) => choices[k]?.checked && !overridden.has(k) && !proposals.some((p) => p.key === k && selection(p, choices).checked),
  );
  const busy = !!(lookup.isFetching || fill.isFetching || names.isFetching || parts.cover?.busy ||
    ((pairingArtists || (remote && draft.credits.length)) && artists.isFetching));
  const matrix = useQuery({
    queryKey: ["norm-matrix", id, body, refresh],
    queryFn: ({ signal }) => api.normalizationMatrix(id, body, signal),
    enabled: step === SUMMARY_STEP && !splitConflict && !busy && !invalid && !stale && !revision,
    ...keep,
  });
  const exporter = useQuery({
    queryKey: ["export-runs"],
    queryFn: api.exportRuns,
    enabled: step === SUMMARY_STEP,
    refetchInterval: step === SUMMARY_STEP ? 2000 : false,
  });
  const exporting = exporter.data?.some((r) => r.status === "running");
  const save = useMutation({
    mutationFn: (action: "save" | "discard" | "exit" | "restart") =>
      api.saveNormalization(
        id,
        version,
        ctx.review_revision,
        action === "discard" || action === "restart" ? null : JSON.stringify(state),
        includeRules,
      ),
    onSuccess: (result, action) => {
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks", id] });
      setVersion(result.version);
      setSaved(action !== "restart");
      setDirty(false);
      setModal(null);
      if (action === "restart") {
        section.reset();
        setInvalid(false);
        setParts({});
        setArt(false);
        setSearch(undefined);
        setEditing(false);
        setDraft(restore({ ...ctx, draft: null }));
        setSelected(ctx.saved_release ?? "none");
        return;
      }
      if (action !== "save") exit.leave();
      else setDraft(state);
    },
  });
  const [pendingRules, setPendingRules] = useState(false);
  const apply = useMutation({
    mutationFn: () => api.metadataApply(id, body),
    onSuccess: (result) => {
      setModal(null);
      if (!result.changeset) return;
      setPendingRules(!includeRules && !!matrix.data && ruleImpact(matrix.data).length > 0);
      setRevision(result.changeset.revision);
      setDirty(false);
      applyHistoryResult(qc, result);
      refreshAfterHistory(qc);
    },
  });
  const undo = useMutation({
    mutationFn: () => api.undo(revision),
    onSuccess: (result) => {
      if (result) {
        applyHistoryResult(qc, result);
        refreshAfterHistory(qc, true);
        close();
      }
    },
  });
  const locked = save.isPending || apply.isPending || undo.isPending;
  const finalCount = step === SUMMARY_STEP && !matrix.isFetching ? matrix.data?.changed_tracks : undefined;
  const summaryCount = finalCount != null ? t("norm.affected", { n: finalCount }) : t("norm.count", { n: total });
  const canApply =
    !coverExpired && !splitConflict &&
    total > 0 &&
    (finalCount !== 0 || body.save_identity) &&
    !!matrix.data &&
    !matrix.error &&
    !busy &&
    !matrix.isFetching &&
    !invalid &&
    !stale &&
    !locked &&
    !exporting &&
    exporter.isSuccess &&
    !unavailable &&
    !unresolved.length;
  const scroll = () => root.current?.closest("[data-dialog-body]")?.scrollTo(0, 0);
  const switchRules = () => {
    const next = restore({ ...base, draft: null });
    section.reset();
    setIncludeRules(pendingMode.current);
    setDraft(next);
    setSelected(next.reference);
    setSearch(undefined);
    setParts({});
    setArt(false);
    setExpired(undefined);
    setModal(null);
    setDirty(true);
    scroll();
  };
  const change = (
    next: number,
    ref = reference,
    acceptLocal = false,
    defaults: (edits: CreditEdit[]) => CreditEdit[] = (edits) => edits,
    chosenMode?: NameMode,
  ) => {
    const store = ref === "none" ? undefined : chosenMode ? selectedStore : draft.store;
    const replaced = ref !== reference || store !== draft.store;
    if (replaced) {
      section.reset();
      setArt(false);
      setParts({});
      setDirty(true);
    }
    setDraft((prev) => {
      const baseChoices = replaced
        ? Object.fromEntries(Object.entries(prev.choices).filter(([, v]) => v.manual))
        : prev.choices;
      const effectiveMode = chosenMode ?? (replaced ? undefined : prev.mode);
      const nextScope = replaced ? {} : prev.scope ?? {};
      const nextDecisions = replaced ? {} : prev.decisions ?? {};
      // Apply the selected mode immediately if proposals are already hydrated in cache
      const hydratedFill = qc.getQueryData<typeof album>(["normalize-release", id, ctx.review_revision, ref, refresh, includeRules, store]);
      const hydratedIntl = qc.getQueryData<typeof lang>(["normalize-intl", id, ctx.review_revision, ref, refresh, includeRules, store, !replaced && !!prev.sibling_lookup]);
      const modeChoices =
        chosenMode && ref !== "none" && hydratedFill?.chosen === ref
          ? applyNameMode(
              chosenMode,
              nextScope,
              replaced ? false : !!prev.swap_all,
              withNameEditors(
                ctx,
                data.tracks,
                propose(ctx, data.tracks, hydratedFill, hydratedIntl?.chosen === ref ? hydratedIntl : undefined),
                hydratedIntl?.chosen === ref ? hydratedIntl : undefined,
              ),
              baseChoices,
              nextDecisions,
            )
          : baseChoices;

      return {
        ...prev,
        step: next,
        reference: ref,
        store,
        local_confirmed: acceptLocal || (!replaced && prev.local_confirmed),
        visited: replaced ? [0] : [...new Set([...prev.visited, step])],
        mode: effectiveMode,
        scope: nextScope,
        swap_all: replaced ? false : prev.swap_all,
        sibling_lookup: replaced ? false : prev.sibling_lookup,
        decisions: nextDecisions,
        ...(replaced
          ? {
              cover: undefined,
              reviewNames: prev.credits.some((c) => c.variant_sources?.some(Boolean)),
              credits: defaults(
                availableCredits(prev.credits, []).map((c) =>
                  c.variant_sources?.some(Boolean)
                    ? {
                        ...c,
                        variant_sources: undefined,
                        international: c.international.map((name, i) => (c.variant_sources?.[i] ? "" : name)),
                      }
                    : c,
                ),
              ),
              choices: modeChoices,
            }
          : {
              choices: modeChoices,
              ...(!prev.visited.includes(0) ? { credits: defaults(prev.credits) } : {}),
            }),
      };
    });
    setModal(null);
    scroll();
  };

  const changedTracks = new Set(ctx.changed_tracks ?? []);
  const recover = () => {
    section.reset();
    const intact = (tid: number) => !changedTracks.has(tid) && !!ctx.tags[tid];
    const fields = Object.entries(choices).filter(([key, choice]) => {
      const ids = key.split(":").slice(2).map(Number);
      const tag = key.split(":")[0]!.toUpperCase();
      return (
        (choice.manual || !choice.checked) &&
        ids.length > 0 &&
        ids.every((tid) => intact(tid) || (!!ctx.tags[tid] && ctx.changed_fields?.[tid]?.includes(tag) === false))
      );
    });
    const retained = availableCredits(draft.credits, []).filter(
      (c) => !c.variant_sources?.some(Boolean) && c.track_ids.every(intact),
    );
    const next = restore({ ...ctx, draft: null });
    setDraft({ ...next, choices: Object.fromEntries(fields), credits: retained });
    setSelected(next.reference);
    setInvalid(false);
    setDirty(true);
    scroll();
  };
  const [target, setTarget] = useState(1);
  const finalGaps = () => {
    const after = new Map(matrix.data?.tracks.map((track) => [track.id, track.after]));
    return requiredOnlineTags(
      {
        ...data,
        tracks: data.tracks.map((track) => ({ ...track, tags: after.get(track.id) ?? track.tags })),
      },
      required,
    );
  };
  const confirmApply = () => {
    if (!remote && !draft.visited.includes(0) && shouldConfirmLocal(finalGaps(), draft.local_confirmed, found)) {
      setTarget(SUMMARY_STEP);
      setModal("local");
    } else setModal("apply");
  };
  const prepare = (next: number) => {
    if (selected === "none") return change(next, selected, true);
    setTarget(next);
    setModal("prepare");
  };
  const needsEdition = step === 0 && selected !== "none" && (!selected || lookup.isFetching);
  const reached = new Set([...draft.visited, ...(step >= 0 ? [step] : [])]);
  const move = (next: number) => {
    if (editing || locked || revision || invalid) return;
    if (needsEdition && next > 0) return;
    if (next > 0 && !reached.has(next) && next !== step + 1) return;
    if (
      step === 0 &&
      next > 0 &&
      selected === "none" &&
      reference === "none" &&
      shouldConfirmLocal(localFields, !!draft.local_confirmed, found, !!lookup.error || lookup.isPaused || lookup.isFetching)
    ) {
      setTarget(next);
      setModal("local");
      return;
    }
    if (step === 0 && next === 0) return;
    if (step === 0 && editionChanged && next > 0) {
      if (draft.visited.some((i) => i > 0) || credits.length || Object.keys(choices).length || cover || saved) {
        setTarget(next);
        setModal("change");
        return;
      }
      return prepare(next);
    }
    if (step === 0 && next > 0 && remote && (!draft.visited.includes(0) || unavailable)) return prepare(next);
    change(next);
  };
  const dismiss = () => {
    if (locked) return;
    if (modal) return cancelModal();
    const back = root.current?.querySelector<HTMLButtonElement>(
      '[data-testid="edition-cancel"], [data-testid="cover-compare-back"]',
    );
    if (back) return back.click();
    if (needsConfirmation) setModal("close");
    else close();
  };
  const error = save.error ?? apply.error ?? undo.error;
  const returnToWorkspace = () => void navigate({ to: "/" });
  const goNext = () =>
    nextId
      ? void navigate({ to: "/album/$albumId", params: { albumId: String(nextId) }, search: { review: "normalize" } })
      : returnToWorkspace();
  const saveDisabled = locked || editing || busy || stale || invalid || editionChanged;

  // Mode / Scope / Swap handlers for Step 1 (NamesReview)
  const effectiveMode = draft.mode ?? recommendedMode(remote, allProposals, hasStoredOriginalTags(ctx, data.tracks));
  const handleModeChange = (nextMode: NameMode) => {
    const nextChoices = applyNameMode(nextMode, {}, false, allProposals, choices, draft.decisions ?? {});
    section.recordPatch(
      { mode: nextMode, scope: {}, swap_all: false, choices: nextChoices },
      t(`norm.modeShort.${nextMode}`),
    );
  };
  const handleScopeChange = (sec: NameScope, val?: NameMode) => {
    const nextScope = { ...(draft.scope ?? {}) };
    if (val) nextScope[sec] = val;
    else delete nextScope[sec];
    const nextChoices = applyNameMode(effectiveMode, nextScope, !!draft.swap_all, allProposals, choices, draft.decisions ?? {});
    section.recordPatch(
      { scope: nextScope, choices: nextChoices },
      t(`norm.sectionRuleFor.${sec}`),
    );
  };
  const handleSwapAll = () => {
    const nextSwap = !draft.swap_all;
    const nextChoices = applyNameMode(effectiveMode, draft.scope ?? {}, nextSwap, allProposals, choices, draft.decisions ?? {});
    section.recordPatch({ swap_all: nextSwap, choices: nextChoices }, t("norm.swapAll"));
  };

  // Pending rows count for Summary callout (matches NamesReview rowState)
  const variantsByBase = new Map<string, (typeof allProposals)[number]>();
  for (const p of allProposals) {
    if (p.intl) variantsByBase.set(`${p.intl.tag}:${p.ids.join(",")}`, p);
  }
  const pendingNamesCount = allProposals.filter((p) => {
    if (p.tag !== "TITLE" && p.tag !== "ALBUM") return false;
    const variant = variantsByBase.get(`${p.tag}:${p.ids.join(",")}`);
    const { pendingWarn, pendingReview } = isPendingNameProposal(p, variant, choices, draft.decisions ?? {});
    return pendingWarn || pendingReview;
  }).length;

  const footer = revision ? (
    <>
      <Button onClick={() => undo.mutate()} disabled={locked}>
        {t("norm.undo")}
      </Button>
      <Button onClick={close}>{t("norm.return")}</Button>
      {nextId && <Button onClick={returnToWorkspace}>{t("norm.workspace")}</Button>}
      <Button variant="primary" onClick={goNext}>
        {nextId ? t("norm.following") : t("norm.workspace")} →
      </Button>
    </>
  ) : (
    <>
      <Button onClick={dismiss}>
        {t("common.close")}
      </Button>
      <Button onClick={() => save.mutate("save")} disabled={saveDisabled} data-testid="norm-save">
        {t("norm.save")}
      </Button>
      {step > (hasRules ? -1 : 0) && (
        <Button disabled={editing || locked || invalid} onClick={() => move(step - 1)}>
          ← {t("norm.back")}
        </Button>
      )}
      <Button
        data-testid="norm-next"
        variant="primary"
        disabled={
          step === SUMMARY_STEP
            ? !canApply
            : needsEdition || invalid || editing || locked || !!parts.cover?.nested || !!parts.cover?.busy
        }
        onClick={() => (step === SUMMARY_STEP ? confirmApply() : move(step + 1))}
      >
        {step === SUMMARY_STEP ? t("norm.apply") : t("norm.next") + " →"}
      </Button>
    </>
  );
  const issues = [...((step === 0 ? found ?? album : album)?.errors ?? []), ...(names.data?.errors ?? [])];
  const stepHints = [
    "norm.identityHint",
    intlActive ? "norm.namesHintIntl" : "norm.namesHintMono",
    includeRules && preview?.plan.tracks.some((track) => track.pictures) ? "norm.dataArtRulesHint" : "norm.dataAndCoverHint",
    "norm.summaryHint",
  ] as const;

  return (
    <Dialog
      enterPrimary
      open
      onClose={dismiss}
      busy={locked}
      size="full"
      title={t("norm.title")}
      testId="normalization"
      className="norm-dialog"
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          <div role="status" className="mr-auto flex flex-wrap items-center gap-2 text-xs">
            <span>
              {revision
                ? t("norm.done")
                : saved && !dirty && cover?.candidate_id === draft.cover?.candidate_id
                  ? t("norm.saved")
                  : summaryCount}
            </span>
            {!revision && (
              <Badge tone={intlActive ? "accent" : "ok"}>
                {t(intlActive ? "norm.contextIntl" : "norm.contextMono")}
              </Badge>
            )}
          </div>
          {footer}
        </div>
      }
    >
      <div ref={root} onFocusCapture={section.endTyping} className="norm-layout" inert={locked}>
        <div className="norm-nav"><div>
          <div className="norm-album">
            <Cover albumId={id} has={!!data.album.cover} size={256} px={164} />
            <h3>{albumTitle(data.album)}</h3>
            <p>{data.album.artist}</p>
            <small>
              {data.album.provider_name} · {t("count.track", { n: data.tracks.length })}
            </small>
          </div>
          <nav aria-label={t("norm.title")}>
            {hasRules && (
              <button
                disabled={invalid || editing || !!revision || !!parts.cover?.nested}
                aria-current={step === -1 ? "step" : undefined}
                data-testid="norm-prepare"
                onClick={() => move(-1)}
              >
                <span>{step !== -1 && includeRules ? "✓" : "·"}</span>
                {t("norm.prepare")}
              </button>
            )}
            {stages.map((k, i) => {
              const unlocked = reached.has(i) || (step === -1 && i === 0);
              return (
                <button
                  disabled={invalid || editing || !!revision || !!parts.cover?.nested || (i > 0 && needsEdition) || !unlocked}
                  key={k}
                  aria-current={i === step ? "step" : undefined}
                  data-testid={"norm-step-" + i}
                  onClick={() => move(i)}
                >
                  <span>{draft.visited.includes(i) ? "✓" : i + 1}</span>
                  {t(k)}
                </button>
              );
            })}
          </nav>
        </div></div>
        <div className="min-w-0 space-y-4">
          <small>
            {step < 0 ? (
              t("norm.start")
            ) : (
              <>
                {t("norm.stageOf", { n: step + 1, total: stages.length })} ·{" "}
                {step === 0
                  ? selected === "none"
                    ? t("norm.local")
                    : selected || t("metadata.lookup")
                  : remote
                    ? reference
                    : t("norm.local")}
                {hasRules && <> · {t(includeRules ? "norm.rulesIn" : "norm.rulesOut")}</>}
              </>
            )}
          </small>
          <h2>{t(step < 0 ? "norm.prepare" : stages[step]!)}</h2>
          <p>{t(step < 0 ? "norm.prepareHint" : stepHints[step]!)}</p>
          {step === 0 && !revision && <p className="text-sm">{t("genres.identity")}</p>}
          {error && <Alert tone="error">{error.message}</Alert>}
          {revision ? (
            <div className="space-y-3">
              <Alert tone="info">{t("norm.done")}</Alert>
              {pendingRules && onRules && (
                <Button onClick={onRules} disabled={locked} data-testid="norm-review-rules">
                  {t("guide.review")}
                </Button>
              )}
            </div>
          ) : (
            <>
              {editing && <p role="status">{t("norm.editing")}</p>}
              {exporting && <Alert tone="warn">{t("onlineFill.exportRunning")}</Alert>}
              {invalid && (
                <Alert tone="warn">
                  <p>{t("norm.recoverHint")}</p>
                  <p>{t("norm.changedTracks", { n: changedTracks.size })}</p>
                  {data.tracks
                    .filter((tr) => changedTracks.has(tr.id))
                    .map((tr) => (
                      <p key={tr.id}>
                        {tr.filename} {ctx.changed_fields?.[tr.id]?.join(", ")}
                      </p>
                    ))}
                  <Button onClick={recover}>{t("norm.recover")}</Button>{" "}
                  <Button onClick={() => setModal("restart")}>{t("norm.restart")}</Button>
                </Alert>
              )}
              {splitConflict && !invalid && !busy && <Alert tone="warn">
                {t("norm.splitConflict")} <Button size="sm" disabled={locked} onClick={() => update({ split_edition: undefined })}>
                  {t("norm.cancelSplit")}
                </Button>
              </Alert>}
              {stale && <Alert tone="warn">{t("metadata.stale")}</Alert>}
              {busy && !(step === 0 && lookup.isFetching) && <Loading />}
              {step >= 0 && !invalid && unavailable && <Alert tone="warn">{t("metadata.unavailable")}</Alert>}
              {remote && names.data?.chosen && names.data.chosen !== reference && (
                <Alert tone="warn">{t("metadata.different")}</Alert>
              )}
              {step >= 0 && !invalid && !!unresolved.length && !busy && (
                <Alert tone="warn">
                  {t("norm.suspended")}{" "}
                  {unresolved.map((k) => (
                    <div key={k}>
                      {k.split(":")[0]} · {choices[k]?.value}{" "}
                      <Button
                        size="sm"
                        onClick={() => {
                          const next = { ...choices };
                          delete next[k];
                          update({ choices: next });
                        }}
                      >
                        {t("norm.discard")}
                      </Button>
                    </div>
                  ))}
                </Alert>
              )}
              {step >= 0 && (step !== 0 || selected !== "none") && (
                <ProviderIssues
                  issues={issues}
                  errors={[step === 0 ? lookup.error : null, fill.error, names.error]}
                  partial={!!(found?.release_candidates.length || active || lang?.fields.length)}
                  busy={busy}
                  retry={() => setRefresh((v) => v + 1)}
                />
              )}
              {matrix.error && step === SUMMARY_STEP && (
                <Alert tone="error">
                  {matrix.error.message}
                  {draft.genres && <p>{t("genres.expired")} <Button size="sm" onClick={() => update({ genres: undefined })}>{t("genres.clear")}</Button></p>}
                  <Button onClick={() => void matrix.refetch()}>{t("norm.retry")}</Button>
                </Alert>
              )}
              {invalid ? (
                <div className="norm-card">
                  {Object.entries(choices).map(([k, v]) => (
                    <p key={k}>
                      {k.split(":")[0]} · {v.value}
                    </p>
                  ))}
                  {credits.map((c, i) => (
                    <p key={i}>
                      {c.tag} · {c.names.join(" · ")}
                    </p>
                  ))}
                </div>
              ) : (
                <>
                  {step >= 1 && <ReviewSources body={body} reference={reference} summary={step === SUMMARY_STEP}
                    proposals={proposals} choices={choices} provider={preview?.provider.name}
                    release={active?.release_candidates.find(r => r.id === reference)} />}
                  {step >= 1 && step <= 2 && !revision && (
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        icon={Undo2}
                        data-testid="norm-section-undo"
                        disabled={editing || locked || !section.canUndo}
                        onClick={section.undo}
                      >
                        {section.lastUndoLabel
                          ? `${t("norm.sectionUndo")}: ${section.lastUndoLabel}`
                          : t("norm.sectionUndo")}
                      </Button>
                      {step === 1 && intlActive && section.hasIntl && (
                        <Button
                          size="sm"
                          data-testid="norm-uncheck-intl"
                          disabled={editing || locked || busy}
                          onClick={section.uncheckIntl}
                        >
                          {t("norm.uncheckIntl", { tag: "*_INTL" })}
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        data-testid="norm-section-clear"
                        disabled={editing || locked || busy || !section.canClear}
                        onClick={section.clearSection}
                      >
                        {t("norm.sectionClear", { section: t(stages[step]!) })}
                      </Button>
                    </div>
                  )}
                  {draft.reviewNames && <Alert tone="warn">{t("norm.reviewAgain")}</Alert>}
                  {step === -1 && preview && (
                    <RuleBaseline
                      preview={base.rule_preview ?? preview}
                      includeRules={includeRules}
                      disabled={locked}
                      onChange={(mode) => {
                        pendingMode.current = mode;
                        if (
                          credits.length ||
                          cover ||
                          draft.genres || draft.split_edition ||
                          Object.keys(choices).length ||
                          reference !== (base.saved_release ?? "none")
                        )
                          setModal("baseline");
                        else switchRules();
                      }}
                    />
                  )}
                  {step === 0 && (
                    <Identify
                      includeRules={includeRules}
                      required={required}
                      album={data}
                      busy={busy}
                      searching={lookup.isFetching}
                      result={selected === "none" ? undefined : search ? found : album}
                      lastTerm={search?.term ?? ""}
                      selected={selected}
                      select={setSelected}
                      search={(term, fresh) => {
                        void qc.invalidateQueries({ queryKey: ["general-settings"] });
                        setSearch(previous => ({ term, fresh, attempt: (previous?.attempt ?? 0) + 1 }));
                      }}
                    />
                  )}
                  {step === 1 && (
                    <NamesReview
                      albumId={id}
                      ctx={ctx}
                      tracks={data.tracks}
                      includeRules={includeRules}
                      remote={remote}
                      edition={lang?.chosen ?? undefined}
                      siblingLookup={!!draft.sibling_lookup}
                      onSiblingLookup={() => update({ sibling_lookup: true })}
                      proposals={allProposals}
                      editionReview={{
                        offers: allProposals.filter((p) => p.scope === "artist" && !p.intl && !!p.online),
                        paired,
                        overridden,
                        choices,
                        change: (next) =>
                          section.changeChoices(next, availableCredits(credits, selectedCredits(allProposals, next))),
                      }}
                      choices={choices}
                      credits={credits}
                      suggestions={lang?.artist_credits}
                      mode={draft.mode}
                      scope={draft.scope ?? {}}
                      swapAll={!!draft.swap_all}
                      forceIntl={!!draft.force_intl}
                      decisions={draft.decisions ?? {}}
                      onModeChange={handleModeChange}
                      onScopeChange={handleScopeChange}
                      onSwapAll={handleSwapAll}
                      onToggleForceIntl={(v) => section.recordPatch({ force_intl: v }, t("norm.variantsToggle"))}
                      onChangeChoices={(next, lbl, retained = credits) =>
                        section.changeChoices(next, availableCredits(retained, selectedCredits(allProposals, next)), lbl)
                      }
                      onChangeCredits={(next, lbl) => section.changeCredits(next, lbl)}
                      onDecide={(updates, nextChoices, lbl) => {
                        const nextDec = { ...(draft.decisions ?? {}) };
                        for (const [k, v] of Object.entries(updates)) {
                          if (v) nextDec[k] = v;
                          else delete nextDec[k];
                        }
                        section.recordPatch({ decisions: nextDec, choices: nextChoices }, lbl);
                      }}
                      onEditingChange={setEditing}
                      initialFilter={namesFilter}
                      disabled={locked}
                    />
                  )}
                  {step === 2 && (
                    <div className="space-y-6">
                      {split && <div className="norm-card space-y-2 wrap-anywhere">
                        <label className="flex items-start gap-2">
                          <input type="checkbox" data-testid="norm-split-edition" checked={!!draft.split_edition}
                            disabled={locked || !!revision || (splitBlocked && !draft.split_edition)}
                            onChange={e => section.recordPatch({ split_edition: e.target.checked ? split : undefined })} />
                          <span><strong>{t("norm.splitEdition")}</strong>
                            <span className="block">{t("norm.splitValues", split)}</span>
                          </span>
                        </label>
                        {!draft.split_edition && <p className="text-sm">{t(splitBlocked ? "norm.splitConflict" : "norm.splitHelp")}</p>}
                      </div>}
                      {genreReview && <GenreReview id={id} ctx={ctx} includeRules={includeRules}
                        selection={draft.genres} disabled={locked || !!revision}
                        change={genres => section.recordPatch({ genres })} />}
                      <FieldReview
                        key="data"
                        editionLabels={ctx.edition_labels}
                        scope="data"
                        tracks={data.tracks}
                        proposals={draft.split_edition ? proposals.filter(p => p.tag !== "EDITION") : proposals}
                        choices={choices}
                        setChoices={section.changeChoices}
                        precision={ctx.precision}
                      />
                      <section className="space-y-3 border-t border-zinc-500/20 pt-4">
                        <h3>{t("metadata.art")}</h3>
                        {!art && (
                          <div className="norm-card space-y-3">
                            <div className="flex flex-wrap items-center gap-4" data-testid="norm-current-cover">
                              <Cover albumId={id} has={!!input.album.cover} size={256} px={140} />
                              <div>
                                <strong>{t(input.album.cover ? "coverSearch.current" : "coverSearch.currentNone")}</strong>
                                {base.current_cover && (
                                  <p>
                                    {base.current_cover.width}×{base.current_cover.height} ·{" "}
                                    {fmtSize(base.current_cover.size)}
                                  </p>
                                )}
                              </div>
                            </div>
                            {includeRules && preview?.plan.tracks.some((track) => track.pictures) && (
                              <p>
                                {t("norm.pictureImpact", {
                                  n: preview.plan.tracks.filter((track) => track.pictures).length,
                                })}
                              </p>
                            )}
                            <Button onClick={() => setArt(true)}>{t("coverSearch.button")}</Button>
                          </div>
                        )}
                      </section>
                    </div>
                  )}
                  {art && (
                    <div hidden={step !== 2}>
                      <CoverReview
                        includeRules={includeRules}
                        folderCover={input.album.cover === "file" ? base.current_cover : null}
                        albumId={id}
                        release={reference}
                        filter="art"
                        choose={setSelected}
                        setParts={setParts}
                        changed={false}
                        otherEdits={total > 0}
                        onClose={close}
                      />
                    </div>
                  )}
                  {cover && (step === SUMMARY_STEP || step === 2) && (
                    <div className="norm-card flex flex-wrap items-center gap-3">
                      {coverExpired ? (
                        <Alert tone="warn">{t("norm.expired")}</Alert>
                      ) : (
                        <img
                          onError={() => setExpired(cover.candidate_id)}
                          src={api.preparedUrl(id, cover.candidate_id, cover.sha256, true)}
                          width="88"
                          alt={t("metadata.art")}
                        />
                      )}
                      {t("metadata.summaryCover")} · {cover.provider}
                      <Button
                        onClick={() => {
                          setArt(false);
                          setParts({});
                          update({ cover: undefined });
                        }}
                      >
                        {t("norm.keepCover")}
                      </Button>
                    </div>
                  )}
                  {step === SUMMARY_STEP && pendingNamesCount > 0 && (
                    <Alert tone="warn" data-testid="norm-summary-pending">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>{t("norm.summaryPending", { n: pendingNamesCount })}</span>
                        <Button
                          size="sm"
                          onClick={() => {
                            setNamesFilter("check");
                            change(1);
                          }}
                        >
                          {t("norm.reviewPending")}
                        </Button>
                      </div>
                    </Alert>
                  )}
                  {step === SUMMARY_STEP && matrix.isFetching && <Spinner />}
                  {step === SUMMARY_STEP && matrix.data && (
                    <>
                      {!!matrix.data.picture_changes && (
                        <Alert tone="info">{t("norm.pictureImpact", { n: matrix.data.picture_changes })}</Alert>
                      )}
                      <MatrixReview
                        includeRules={includeRules}
                        data={matrix.data}
                        tracks={data.tracks}
                        albumKeys={ctx.schema.album}
                      />
                    </>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </div>
      {modal === "prepare" && (
        <EditionPreparation
          request={{ ...editionRequest, store: selectedStore, siblingLookup: !editionChanged && !!draft.sibling_lookup }}
          release={selected}
          album={data}
          ctx={ctx}
          credits={credits}
          initialMode={draft.mode}
          onBack={() => setModal(null)}
          onContinue={(defaults, chosenMode) => change(target, selected, false, defaults, chosenMode)}
        />
      )}
      {modal === "local" && (
        <LocalConfirmation
          fields={step === SUMMARY_STEP ? finalGaps() : localFields}
          onBack={() => (step === SUMMARY_STEP ? change(0) : setModal(null))}
          onContinue={() => {
            change(target, "none", true);
            if (step === SUMMARY_STEP) setModal("apply");
          }}
        />
      )}
      <Dialog
        enterPrimary={modal === "apply" || modal === "close"}
        open={!!modal && modal !== "local" && modal !== "prepare"}
        onClose={cancelModal}
        busy={locked}
        size={modal === "apply" ? "lg" : "md"}
        testId="norm-confirm"
        title={t(
          modal === "baseline"
            ? "norm.switchRules"
            : modal === "restart"
              ? "norm.restart"
              : modal === "apply"
                ? "norm.apply"
                : modal === "change"
                  ? "norm.change"
                  : "norm.exit",
        )}
        footer={
          <>
            <Button onClick={cancelModal} disabled={locked}>
              {t("norm.back")}
            </Button>
            {modal === "close" ? (
              <>
                <Button disabled={locked} onClick={() => (saved ? save.mutate("discard") : exit.leave())}>
                  {t("norm.discard")}
                </Button>
                <Button disabled={saveDisabled} variant="primary" onClick={() => save.mutate("exit")}>
                  {t("norm.save")}
                </Button>
              </>
            ) : (
              <Button
                variant="primary"
                data-testid="norm-confirm-ok"
                disabled={locked || (modal === "apply" && !canApply)}
                onClick={() =>
                  modal === "baseline"
                    ? switchRules()
                    : modal === "restart"
                      ? save.mutate("restart")
                      : modal === "apply"
                        ? apply.mutate()
                        : prepare(target)
                }
              >
                {t(
                  modal === "baseline"
                    ? "norm.switchRules"
                    : modal === "restart"
                      ? "norm.restart"
                      : modal === "apply"
                        ? "norm.apply"
                        : "norm.change",
                )}
              </Button>
            )}
          </>
        }
      >
        <p className="whitespace-pre-line">
          {t(
            modal === "baseline"
              ? "norm.switchHint"
              : modal === "restart"
                ? "norm.resetHint"
                : modal === "apply"
                  ? "norm.summaryHint"
                  : modal === "change"
                    ? "norm.dependencies"
                    : "norm.closeHint",
          )}
        </p>
        {modal === "change" && (
          <div className="space-y-1">
            <p>
              {reference === "none" ? t("norm.local") : reference} → {selected === "none" ? t("norm.local") : selected}
            </p>
            <p>
              {[
                ...new Set(
                  proposals.filter((p) => !choices[p.key]?.manual && selection(p, choices).checked).map((p) => p.tag),
                ),
              ].join(" · ")}
            </p>
            {draft.genres && <p>{t("genres.preserved")}</p>}
            {cover && (
              <p>
                {t("metadata.art")} · {cover.provider}
              </p>
            )}
            {credits.some((c) => c.variant_sources?.some(Boolean)) && <p>{t("norm.reviewAgain")}</p>}
          </div>
        )}
        {modal === "apply" && (
          <p>
            {includeRules && <strong className="block">{t("norm.combined")}</strong>}
            {summaryCount} ·{" "}
            <span className="inline-block max-w-full [overflow-wrap:anywhere]">
              {reference === "none" ? t("norm.local") : reference}
            </span>
          </p>
        )}
        {error && <Alert tone="error">{error.message}</Alert>}
      </Dialog>
    </Dialog>
  );
}
