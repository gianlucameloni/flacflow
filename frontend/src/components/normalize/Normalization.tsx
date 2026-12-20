import { useReviewExit } from "../../hooks/useReviewExit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Undo2 } from "lucide-react";
import { useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import { api } from "../../api/client";
import type { AlbumContext, Decision } from "../../api/normalization";
import type { AlbumTracks, ReviewCommit } from "../../api/types";
import { applyHistoryResult } from "../../hooks/useHistory";
import { refreshAfterHistory } from "../../api/historyQueue";
import { fmtSize, useT } from "../../i18n";
import { albumTitle } from "../../lib";
import { AlbumArtists } from "../AlbumArtists";
import { Cover } from "../Cover";
import { CoverReview } from "../CoverReview";
import type { Parts } from "../reviewDraft";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { EditionPreparation, useEditionData } from "./EditionPreparation";
import { FieldReview } from "./FieldReview";
import { Identify, requiredOnlineTags, shouldConfirmLocal } from "./Identify";
import { LocalConfirmation, ProviderIssues } from "./ReviewAlerts";
import { RuleBaseline } from "./RuleBaseline";
import { lookup as tagValues } from "../../grid/tags";
import { MatrixReview, ruleImpact } from "./MatrixReview";
import { type Choices, compile, propose, selection, withNameEditors } from "./decisions";
import { selectedCredits } from "./ArtistOffers";
import { useSectionUndo } from "./useSectionUndo";
import { guideStages } from "./stages";
import "./normalize.css";

const stages = guideStages.map(([, label]) => label);
interface Draft {
  format: 1;
  step: number;
  local_confirmed?: boolean;
  reference: string;
  choices: Choices;
  credits: CreditEdit[];
  visited: number[];
  reviewNames?: boolean;
  cover?: ReviewCommit["cover"];
}
interface Props {
  data: AlbumTracks;
  nextId?: number;
  close: () => void;
  start?: string;
  onRules?: () => void;
}
function restore(ctx: AlbumContext, start?: string): Draft {
  const requested = guideStages.findIndex(([field]) => field === start);
  const fallback: Draft = {
    format: 1,
    step: requested < 0 && ctx.rule_preview?.plan.tracks.length ? -1 : Math.max(0, requested),
    reference: ctx.saved_release ?? "none",
    choices: {},
    credits: [],
    visited: [],
  };
  if (ctx.draft) {
    try {
      const value = JSON.parse(ctx.draft.decisions) as Draft;
      if (
        value.format === 1 &&
        Number.isInteger(value.step) &&
        (value.step === -1 || stages[value.step]) &&
        typeof value.reference === "string" &&
        Array.isArray(value.credits) &&
        Array.isArray(value.visited) &&
        value.choices
      )
        return { ...value, step: requested >= 0 ? requested : Math.max(value.step, fallback.step) };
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
  const preview = base.rule_preview;
  const hasRules = !!preview?.plan.tracks.length;
  const [includeRules, setIncludeRules] = useState(() =>
    !!preview && (base.draft ? !!base.draft.include_rules : hasRules),
  );
  const ctx: AlbumContext = includeRules && preview ? { ...base, ...preview } : base;
  const data = includeRules ? {
    ...source, tracks: source.tracks.map(track => {
      const tags = ctx.tags[track.id] ?? track.tags;
      const disc = parseInt(tagValues(tags, "DISCNUMBER")?.[0] ?? "", 10);
      return { ...track, tags, disc: Number.isFinite(disc) ? disc : track.disc };
    }),
  } : source;
  const ruleCount = includeRules && preview ? preview.plan.tracks.reduce(
    (n, track) => n + track.tags.length + Number(!!track.pictures), 0,
  ) : 0;
  const [draft, setDraft] = useState(() => restore(ctx, start));
  const [version, setVersion] = useState(ctx.version);
  const [saved, setSaved] = useState(!!ctx.draft);
  const [dirty, setDirty] = useState(false);
  const [invalid, setInvalid] = useState(
    !!ctx.draft &&
      ctx.review_revision !== ctx.draft.revision &&
      (!ctx.decision_revision || ctx.decision_revision !== ctx.draft.decision_revision),
  );
  const [prompt, setModal] = useState<"prepare" | "baseline" | "local" | "change" | "close" | "apply" | "restart" | null>(null);
  const [search, setSearch] = useState<string>();
  // "none" uses local metadata. An empty selection is an online search awaiting a release.
  const [selected, setSelected] = useState(draft.reference);
  const [editing, setEditing] = useState(false);
  const [parts, setParts] = useState<Parts>({});
  const [art, setArt] = useState(false);
  const [expired, setExpired] = useState<string>();
  const [revision, setRevision] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const { step, reference, choices } = draft;
  const remote = reference !== "none";
  const required = ctx.schema.required.filter(key => ctx.online_fillable?.includes(key));
  const localFields = requiredOnlineTags(data, required);
  const update = (patch: Partial<Draft>) => {
    setDraft((prev) => ({ ...prev, ...patch, visited: prev.visited.filter((i) => i < prev.step) }));
    setDirty(true);
  };
  const lookup = useQuery({
    queryKey: ["normalize-search", id, ctx.review_revision, search, refresh],
    queryFn: () => api.onlineFill(id, search ?? "", "none", "validate", includeRules),
    enabled: search !== undefined && !revision,
    ...keep,
  });
  const found = lookup.data;
  const editionRequest = { id, revision: ctx.review_revision, includeRules, refresh, found };
  const { fill, names } = useEditionData(editionRequest, reference, step >= 0 && remote && !revision && !invalid);
  const album = fill.data;
  const lang = names.data?.chosen === reference ? names.data : undefined;
  const active = album?.chosen === reference ? album : undefined;
  // An explicitly edited credit owns its occurrence, including splits and international variants.
  const allProposals = withNameEditors(ctx, data.tracks, propose(ctx, data.tracks, active, lang), lang);
  // A single edit can span existing credits and matching names supplied by the edition.
  // Keep only the occurrences that still exist when a fill or release changes.
  const availableCredits = (edits: CreditEdit[], fills: CreditEdit[]) => {
    const supplied = new Set(fills.flatMap(c => c.track_ids.map(id => JSON.stringify([c.tag, id, c.original]))));
    return edits.flatMap(c => {
      const track_ids = c.track_ids.filter(id => tagValues(ctx.tags[id] ?? {}, c.tag)?.[c.index] === c.original ||
        supplied.has(JSON.stringify([c.tag, id, c.original])));
      return track_ids.length ? [{ ...c, track_ids }] : [];
    });
  };
  const credits = availableCredits(draft.credits, selectedCredits(allProposals, choices));
  const overridden = new Set(allProposals.filter(p => p.scope === "artist" && p.replace &&
    credits.some(c => c.tag === p.tag && c.track_ids.some(id => p.ids.includes(id)))).map(p => p.key));
  const proposals = allProposals.filter(p => !overridden.has(p.key));
  const section = useSectionUndo(step, draft, allProposals, update);
  const cover = parts.cover?.cover ?? draft.cover;
  const needsConfirmation = !invalid && !revision &&
    (dirty || editing || cover?.candidate_id !== draft.cover?.candidate_id || selected !== reference);
  const exit = useReviewExit(needsConfirmation, "normalize", close);
  const modal = exit.pending ? "close" : prompt;
  const cancelModal = () => exit.pending ? exit.stay() : setModal(null);
  const coverExpired = !!cover && cover.candidate_id === expired;
  const state = {
    ...draft,
    cover,
    choices: {
      ...Object.fromEntries(proposals.filter((p) => p.selected).map((p) => [p.key, selection(p, {})])),
      ...choices,
    },
  };
  const changes = compile(proposals, choices);
  const body: Decision = {
    ...changes,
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
  const busy = !!(lookup.isFetching || fill.isFetching || names.isFetching || parts.cover?.busy);
  const matrix = useQuery({
    queryKey: ["norm-matrix", id, body, refresh],
    queryFn: ({ signal }) => api.normalizationMatrix(id, body, signal),
    enabled: step === 5 && !busy && !invalid && !stale && !revision,
    ...keep,
  });
  const exporter = useQuery({
    queryKey: ["export-runs"],
    queryFn: api.exportRuns,
    enabled: step === 5,
    refetchInterval: step === 5 ? 2000 : false,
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
  const finalCount = step === 5 && !matrix.isFetching ? matrix.data?.changed_tracks : undefined;
  const summaryCount = finalCount != null ? t("norm.affected", { n: finalCount }) : t("norm.count", { n: total });
  const canApply =
    !coverExpired &&
    total > 0 && (finalCount !== 0 || body.save_identity) &&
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
    setIncludeRules(!includeRules);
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
  const change = (next: number, ref = reference, acceptLocal = false,
    defaults: (edits: CreditEdit[]) => CreditEdit[] = edits => edits) => {
    const replaced = ref !== reference;
    if (replaced) {
      section.reset();
      setArt(false);
      setParts({});
      setDirty(true);
    }
    setDraft((prev) => ({
      ...prev,
      step: next,
      reference: ref,
      local_confirmed: acceptLocal || (!replaced && prev.local_confirmed),
      visited: replaced ? [0] : [...new Set([...prev.visited, step])],
      ...(replaced
        ? {
            cover: undefined,
            reviewNames: prev.credits.some((c) => c.variant_sources?.some(Boolean)),
            credits: defaults(availableCredits(prev.credits, []).map((c) =>
              c.variant_sources?.some(Boolean)
                ? {
                    ...c,
                    variant_sources: undefined,
                    international: c.international.map((name, i) => (c.variant_sources?.[i] ? "" : name)),
                  }
                : c,
            )),
            choices: Object.fromEntries(Object.entries(prev.choices).filter(([, v]) => v.manual)),
          }
        : !prev.visited.includes(0) ? { credits: defaults(prev.credits) } : {}),
    }));
    setModal(null);
    scroll();
  };
  const changedTracks = new Set(ctx.changed_tracks ?? []);
  const recover = () => {
    section.reset();
    // Restore only edits whose local inputs are intact. No old offer or artwork token is reused.
    const intact = (id: number) => !changedTracks.has(id) && !!ctx.tags[id];
    const fields = Object.entries(choices).filter(([key, choice]) => {
      const ids = key.split(":").slice(2).map(Number);
      const tag = key.split(":")[0]!.toUpperCase();
      return (choice.manual || !choice.checked) && ids.length > 0 && ids.every(id =>
        intact(id) || (!!ctx.tags[id] && ctx.changed_fields?.[id]?.includes(tag) === false)
      );
    });
    const retained = availableCredits(draft.credits, []).filter((c) => !c.variant_sources?.some(Boolean) && c.track_ids.every(intact));
    const next = restore({ ...ctx, draft: null });
    setDraft({ ...next, choices: Object.fromEntries(fields), credits: retained });
    setSelected(next.reference);
    setInvalid(false);
    setDirty(true);
    scroll();
  };
  const [target, setTarget] = useState(1);
  // A direct link can skip Identification. Check only gaps still present in the final preview.
  const finalGaps = () => {
    const after = new Map(matrix.data?.tracks.map(track => [track.id, track.after]));
    return requiredOnlineTags({
      ...data,
      tracks: data.tracks.map(track => ({ ...track, tags: after.get(track.id) ?? track.tags })),
    }, required);
  };
  const confirmApply = () => {
    if (!remote && !draft.visited.includes(0) && shouldConfirmLocal(finalGaps(), draft.local_confirmed, found)) {
      setTarget(5);
      setModal("local");
    } else setModal("apply");
  };
  const prepare = (next: number) => {
    if (selected === "none") return change(next, selected, true);
    setTarget(next);
    setModal("prepare");
  };
  const needsEdition = step === 0 && selected !== "none" && (!selected || lookup.isFetching);
  const move = (next: number) => {
    if (editing || locked || revision || invalid) return;
    if (needsEdition && next > 0) return;
    if (step === 0 && next > 0 && selected === "none" && reference === "none" &&
        shouldConfirmLocal(localFields, !!draft.local_confirmed, found, !!lookup.error || lookup.isPaused || lookup.isFetching)) {
      setTarget(next);
      setModal("local");
      return;
    }
    if (step === 0 && next === 0) return;
    if (step === 0 && selected !== reference && next > 0) {
      if (draft.visited.some(i => i > 0) || credits.length || Object.keys(choices).length || cover || saved) {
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
  const goNext = () =>
    nextId
      ? void navigate({ to: "/album/$albumId", params: { albumId: String(nextId) }, search: { review: "normalize" } })
      : void navigate({ to: "/" });
  const saveDisabled = locked || editing || busy || stale || invalid || selected !== reference;
  const footer = revision ? (
    <>
      <Button onClick={() => undo.mutate()} disabled={locked}>
        {t("norm.undo")}
      </Button>
      <Button onClick={close}>{t("norm.return")}</Button>
      <Button variant="primary" onClick={goNext}>
        {nextId ? t("norm.following") : t("common.workspace")} →
      </Button>
    </>
  ) : (
    <>
      <Button variant="ghost" onClick={dismiss}>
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
        disabled={step === 5 ? !canApply : needsEdition || invalid || editing || locked || !!parts.cover?.nested || !!parts.cover?.busy}
        onClick={() => (step === 5 ? confirmApply() : move(step + 1))}
      >
        {step === 5
          ? t("norm.apply")
          : t("norm.next") + " →"}
      </Button>
    </>
  );
  const issues = [...((step === 0 ? found ?? album : album)?.errors ?? []), ...(names.data?.errors ?? [])];
  return (
    <Dialog
      open
      onClose={dismiss}
      busy={locked}
      size="full"
      title={t("norm.title")}
      testId="normalization"
      className="norm-dialog"
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          <div role="status" className="mr-auto text-xs">
            {revision
              ? t("norm.done")
              : saved && !dirty && cover?.candidate_id === draft.cover?.candidate_id
                ? t("norm.saved")
                : summaryCount}
          </div>
          {footer}
        </div>
      }
    >
      <div ref={root} onFocusCapture={section.endTyping} className="norm-layout" inert={locked}>
        <div className="norm-nav">
          <div className="norm-album">
            <Cover albumId={id} has={!!data.album.cover} size={256} px={164} />
            <h3>{albumTitle(data.album)}</h3>
            <p>{data.album.artist}</p>
            <small>
              {data.album.provider_name} · {t("count.track", { n: data.tracks.length })}
            </small>
          </div>
          <nav aria-label={t("norm.title")}>
            {hasRules && <button
              disabled={invalid || editing || !!revision || !!parts.cover?.nested}
              aria-current={step === -1 ? "step" : undefined}
              data-testid="norm-prepare" onClick={() => move(-1)}>
              <span>{step !== -1 && includeRules ? "✓" : "·"}</span>{t("norm.prepare")}
            </button>}
            {stages.map((k, i) => (
              <button
                disabled={invalid || editing || !!revision || !!parts.cover?.nested || (i > 0 && needsEdition)}
                key={k}
                aria-current={i === step ? "step" : undefined}
                data-testid={"norm-step-" + i}
                onClick={() => move(i)}
              >
                <span>{draft.visited.includes(i) ? "✓" : i + 1}</span>
                {t(k)}
              </button>
            ))}
          </nav>
        </div>
        <div className="min-w-0 space-y-4">
          <small>
            {step < 0 ? t("norm.start") : <>{t("norm.stage", { n: step + 1 })} · {step === 0 ? (selected === "none" ? t("norm.local") : selected || t("metadata.lookup")) : remote ? reference : t("norm.local")}
              {hasRules && <> · {t(includeRules ? "norm.rulesIn" : "norm.rulesOut")}</>}</>}
          </small>
          <h2>{t(step < 0 ? "norm.prepare" : stages[step]!)}</h2>
          <p>
            {t(step < 0 ? "norm.prepareHint" :
              (
                [
                  "norm.identityHint",
                  "norm.artistHint",
                  "norm.albumHint",
                  "norm.trackHint",
                  includeRules && preview?.plan.tracks.some(track => track.pictures) ? "norm.artRules" : "norm.artHint",
                  "norm.summaryHint",
                ] as const
              )[step]!,
            )}
          </p>
          {error && <Alert tone="error">{error.message}</Alert>}
          {revision ? (
            <div className="space-y-3">
              <Alert tone="info">{t("norm.done")}</Alert>
              {pendingRules && onRules && (
                <Button onClick={onRules} disabled={locked} data-testid="norm-review-rules">{t("guide.review")}</Button>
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
                      <p key={tr.id}>{tr.filename} {ctx.changed_fields?.[tr.id]?.join(", ")}</p>
                    ))}
                  <Button onClick={recover}>{t("norm.recover")}</Button>{" "}
                  <Button onClick={() => setModal("restart")}>{t("norm.restart")}</Button>
                </Alert>
              )}
              {stale && <Alert tone="warn">{t("metadata.stale")}</Alert>}
              {busy && (
                <div role="status">
                  <Spinner /> {t("common.loading")}
                </div>
              )}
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
              {step >= 0 && (step !== 0 || selected !== "none") && <ProviderIssues issues={issues} errors={[step === 0 ? lookup.error : null, fill.error, names.error]}
                partial={!!(found?.release_candidates.length || active || lang?.fields.length)}
                busy={busy} retry={() => setRefresh(v => v + 1)} />}
              {matrix.error && step === 5 && (
                <Alert tone="error">
                  {matrix.error.message} <Button onClick={() => void matrix.refetch()}>{t("norm.retry")}</Button>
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
                  {step >= 1 && step <= 3 && !revision && (
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" icon={Undo2} data-testid="norm-section-undo"
                        disabled={editing || locked || !section.canUndo} onClick={section.undo}>
                        {t("norm.sectionUndo")}
                      </Button>
                      {section.hasIntl && (
                        <Button size="sm" data-testid="norm-uncheck-intl" disabled={editing || locked || busy}
                          onClick={section.uncheckIntl}>
                          {t("norm.uncheckIntl", { tag: step === 2 ? "ALBUM_INTL" : "TITLE_INTL" })}
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" data-testid="norm-section-clear"
                        disabled={editing || locked || busy || !section.canClear} onClick={section.clearSection}>
                        {t("norm.sectionClear", { section: t(stages[step]!) })}
                      </Button>
                    </div>
                  )}
                  {draft.reviewNames && <Alert tone="warn">{t("norm.reviewAgain")}</Alert>}
                  {step === -1 && preview && (
                    <RuleBaseline preview={preview} includeRules={includeRules} disabled={locked}
                      onChange={() => {
                        if (credits.length || cover || Object.keys(choices).length || reference !== (base.saved_release ?? "none"))
                          setModal("baseline");
                        else switchRules();
                      }} />
                  )}
                  {step === 0 && (
                    <Identify includeRules={includeRules} required={required}
                      album={data}
                      busy={busy}
                      result={selected === "none" ? undefined : found ?? album}
                      selected={selected}
                      select={setSelected}
                      search={(term) => {
                        if (term === search) void lookup.refetch();
                        else setSearch(term);
                      }}
                    />
                  )}
                  {step === 1 && (
                    <>
                      <AlbumArtists includeRules={includeRules} simulatedTracks={data.tracks}
                        albumId={id}
                        editionReview={{ offers: allProposals.filter(p => p.scope === "artist"), overridden,
                          choices, change: next => section.changeChoices(next, availableCredits(credits, selectedCredits(allProposals, next))) }}
                        edits={credits}
                        onChange={section.changeCredits}
                        onEditingChange={setEditing}
                        edition={lang?.chosen ?? undefined}
                        suggestions={lang?.artist_credits}
                        disabled={locked}
                      />
                    </>
                  )}
                  {(step === 2 || step === 3) && (
                    <FieldReview
                      key={step}
                      scope={step === 2 ? "album" : "track"}
                      tracks={data.tracks}
                      proposals={proposals}
                      choices={choices}
                      setChoices={section.changeChoices}
                      precision={ctx.precision}
                    />
                  )}
                  {step === 4 && !art && (
                    <div className="norm-card space-y-3">
                      <div className="flex flex-wrap items-center gap-4" data-testid="norm-current-cover">
                        <Cover albumId={id} has={!!input.album.cover} size={256} px={180} />
                        <div>
                          <strong>{t(input.album.cover ? "coverSearch.current" : "coverSearch.currentNone")}</strong>
                          {base.current_cover && (
                            <p>{base.current_cover.width}×{base.current_cover.height} · {fmtSize(base.current_cover.size)}</p>
                          )}
                        </div>
                      </div>
                      {includeRules && preview?.plan.tracks.some(track => track.pictures) && (
                        <p>{t("norm.pictureImpact", { n: preview.plan.tracks.filter(track => track.pictures).length })}</p>
                      )}
                      <Button
                        onClick={() => {
                          setArt(true);
                        }}
                      >
                        {t("coverSearch.button")}
                      </Button>
                    </div>
                  )}
                  {art && (
                    <div hidden={step !== 4}>
                      <CoverReview includeRules={includeRules}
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
                  {cover && (step === 5 || step === 4) && (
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
                  {step === 5 && matrix.isFetching && <Spinner />}
                  {step === 5 && matrix.data && (
                    <>
                      {!!matrix.data.picture_changes && <Alert tone="info">{t("norm.pictureImpact", { n: matrix.data.picture_changes })}</Alert>}
                      <MatrixReview includeRules={includeRules} data={matrix.data} tracks={data.tracks} albumKeys={ctx.schema.album} />
                    </>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </div>
      {modal === "prepare" && (
        <EditionPreparation request={editionRequest} release={selected} album={data} ctx={ctx} credits={credits}
          onBack={() => setModal(null)} onContinue={defaults => change(target, selected, false, defaults)} />
      )}
      {modal === "local" && <LocalConfirmation fields={step === 5 ? finalGaps() : localFields}
        onBack={() => step === 5 ? change(0) : setModal(null)}
        onContinue={() => {
          change(target, "none", true);
          if (step === 5) setModal("apply");
        }} />}
      <Dialog
        open={!!modal && modal !== "local" && modal !== "prepare"}
        onClose={cancelModal}
        busy={locked}
        size={modal === "apply" ? "lg" : "md"}
        testId="norm-confirm"
        title={t(
          modal === "baseline" ? "norm.switchRules" : modal === "restart"
            ? "norm.restart"
            : modal === "apply"
              ? "norm.apply"
              : modal === "change"
                ? "norm.change"
                : "norm.exit",
        )}
        footer={
          <>
            <Button onClick={cancelModal} disabled={locked}>{t("norm.back")}</Button>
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
                  modal === "baseline" ? switchRules() : modal === "restart"
                    ? save.mutate("restart")
                    : modal === "apply"
                      ? apply.mutate()
                      : prepare(target)
                }
              >
                {t(modal === "baseline" ? "norm.switchRules" : modal === "restart" ? "norm.restart" : modal === "apply" ? "norm.apply" : "norm.change")}
              </Button>
            )}
          </>
        }
      >
        <p className="whitespace-pre-line">
          {t(
            modal === "baseline" ? "norm.switchHint" : modal === "restart"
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
            {summaryCount} · <span className="inline-block max-w-full [overflow-wrap:anywhere]">{reference === "none" ? t("norm.local") : reference}</span>
          </p>
        )}
        {error && <Alert tone="error">{error.message}</Alert>}
      </Dialog>
    </Dialog>
  );
}
