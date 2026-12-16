import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import { api } from "../../api/client";
import type { AlbumContext, Decision } from "../../api/normalization";
import type { AlbumTracks, ReviewCommit } from "../../api/types";
import { applyHistoryResult } from "../../hooks/useHistory";
import { refreshAfterHistory } from "../../api/historyQueue";
import { useT } from "../../i18n";
import { albumTitle } from "../../lib";
import { AlbumArtists } from "../AlbumArtists";
import { Cover } from "../Cover";
import { CoverReview } from "../CoverReview";
import { SOURCE_NAME } from "../intlShared";
import type { Parts } from "../reviewDraft";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { FieldReview } from "./FieldReview";
import { Identify } from "./Identify";
import { MatrixReview, ruleImpact } from "./MatrixReview";
import { type Choices, compile, propose, selection } from "./decisions";
import "./normalize.css";

const stages = ["metadata.identity", "norm.artists", "norm.album", "norm.tracks", "metadata.art", "norm.summary"] as const;
interface Draft {
  format: 1;
  step: number;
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
  const requested = ["identity", "artists", "fields", "names", "art", "summary"].indexOf(start ?? "");
  const fallback: Draft = {
    format: 1,
    step: Math.max(0, requested),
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
        stages[value.step] &&
        typeof value.reference === "string" &&
        Array.isArray(value.credits) &&
        Array.isArray(value.visited) &&
        value.choices
      )
        return requested < 0 ? value : { ...value, step: requested };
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

function Session({ data, nextId, close, context, start, onRules }: Props & { context: AlbumContext }) {
  const t = useT(),
    qc = useQueryClient(),
    navigate = useNavigate();
  const id = data.album.id;
  // Freeze the input for this session. A background refetch must not silently rebase a decision.
  const [ctx] = useState(context);
  const [draft, setDraft] = useState(() => restore(ctx, start));
  const [version, setVersion] = useState(ctx.version);
  const [saved, setSaved] = useState(!!ctx.draft);
  const [dirty, setDirty] = useState(false);
  const [invalid, setInvalid] = useState(
    !!ctx.draft &&
      ctx.review_revision !== ctx.draft.revision &&
      (!ctx.decision_revision || ctx.decision_revision !== ctx.draft.decision_revision),
  );
  const [modal, setModal] = useState<"change" | "close" | "apply" | "restart" | null>(null);
  const [search, setSearch] = useState<string>();
  const [selected, setSelected] = useState(draft.reference);
  const [editing, setEditing] = useState(false);
  const [parts, setParts] = useState<Parts>({});
  const [art, setArt] = useState(false);
  const [expired, setExpired] = useState<string>();
  const [revision, setRevision] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const { step, reference, credits, choices } = draft;
  const remote = reference !== "none";
  const update = (patch: Partial<Draft>) => {
    setDraft((prev) => ({ ...prev, ...patch, visited: prev.visited.filter((i) => i < prev.step) }));
    setDirty(true);
  };
  const lookup = useQuery({
    queryKey: ["normalize-search", id, ctx.review_revision, search, refresh],
    queryFn: () => api.onlineFill(id, search ?? "", "none", "validate"),
    enabled: search !== undefined && !revision,
    ...keep,
  });
  const found = lookup.data;
  const sameMatch = found?.chosen === reference && found.confirmed;
  const fill = useQuery({
    queryKey: ["normalize-release", id, ctx.review_revision, reference, refresh],
    queryFn: () => api.onlineFill(id, "", reference, "validate"),
    enabled: remote && !sameMatch && !revision && !invalid,
    ...keep,
  });
  const album = sameMatch ? found : fill.data;
  const names = useQuery({
    queryKey: ["normalize-intl", id, ctx.review_revision, reference, refresh],
    queryFn: () => api.intlTitles(id, "", reference),
    enabled: remote && !revision && !invalid,
    ...keep,
  });
  const lang = names.data?.chosen === reference ? names.data : undefined;
  const active = album?.chosen === reference ? album : undefined;
  const proposals = propose(ctx, data.tracks, active, lang);
  const cover = parts.cover?.cover ?? draft.cover;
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
    revision: ctx.review_revision,
    release: remote ? reference : null,
    save_identity: draft.visited.includes(0) && reference !== (ctx.saved_release ?? "none"),
    draft_version: version,
    credit_edits: credits,
    cover,
  };
  const total =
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
    (k) => choices[k]?.checked && !proposals.some((p) => p.key === k && selection(p, choices).checked),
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
      ),
    onSuccess: (result, action) => {
      void qc.invalidateQueries({ queryKey: ["albums"] });
      void qc.invalidateQueries({ queryKey: ["album-tracks", id] });
      setVersion(result.version);
      setSaved(action !== "restart");
      setDirty(false);
      setModal(null);
      if (action === "restart") {
        setInvalid(false);
        setParts({});
        setArt(false);
        setSearch(undefined);
        setEditing(false);
        setDraft(restore({ ...ctx, draft: null }));
        setSelected(ctx.saved_release ?? "none");
        return;
      }
      if (action !== "save") close();
      else setDraft(state);
    },
  });
  const [pendingRules, setPendingRules] = useState(false);
  const apply = useMutation({
    mutationFn: () => api.metadataApply(id, body),
    onSuccess: (result) => {
      setModal(null);
      if (!result.changeset) return;
      setPendingRules(!!matrix.data && ruleImpact(matrix.data).length > 0);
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
  const canApply =
    !coverExpired &&
    total > 0 &&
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
  const change = (next: number, ref = reference) => {
    const replaced = ref !== reference;
    if (replaced) {
      setArt(false);
      setParts({});
      setDirty(true);
    }
    setDraft((prev) => ({
      ...prev,
      step: next,
      reference: ref,
      visited: replaced ? [0] : [...new Set([...prev.visited, step])],
      ...(replaced
        ? {
            cover: undefined,
            reviewNames: prev.credits.some((c) => c.variant_sources?.some(Boolean)),
            credits: prev.credits.map((c) =>
              c.variant_sources?.some(Boolean)
                ? {
                    ...c,
                    variant_sources: undefined,
                    international: c.international.map((name, i) => (c.variant_sources?.[i] ? "" : name)),
                  }
                : c,
            ),
            choices: Object.fromEntries(Object.entries(prev.choices).filter(([, v]) => v.manual || !v.checked)),
          }
        : {}),
    }));
    setModal(null);
    scroll();
  };
  const changedTracks = new Set(ctx.changed_tracks ?? []);
  const recover = () => {
    // Restore only edits whose local inputs are intact. No old offer or artwork token is reused.
    const intact = (id: number) => !changedTracks.has(id) && !!ctx.tags[id];
    const fields = Object.entries(choices).filter(([key, choice]) => {
      const ids = key.split(":").slice(2).map(Number);
      const tag = key.split(":")[0]!.toUpperCase();
      return (choice.manual || !choice.checked) && ids.length > 0 && ids.every(id =>
        intact(id) || (!!ctx.tags[id] && ctx.changed_fields?.[id]?.includes(tag) === false)
      );
    });
    const retained = credits.filter((c) => !c.variant_sources?.some(Boolean) && c.track_ids.every(intact));
    const next = restore({ ...ctx, draft: null });
    setDraft({ ...next, choices: Object.fromEntries(fields), credits: retained });
    setSelected(next.reference);
    setInvalid(false);
    setDirty(true);
    scroll();
  };
  const [target, setTarget] = useState(1);
  const move = (next: number) => {
    if (editing || locked || revision || invalid) return;
    if (step === 0 && selected !== reference) {
      if (draft.visited.length || dirty || cover || saved) {
        setTarget(next);
        setModal("change");
        return;
      }
      return change(next, selected);
    }
    change(next);
  };
  const dismiss = () => {
    if (locked) return;
    if (modal) {
      setModal(null);
      return;
    }
    const back = root.current?.querySelector<HTMLButtonElement>(
      '[data-testid="edition-cancel"], [data-testid="cover-compare-back"]',
    );
    if (back) return back.click();
    if (
      !invalid &&
      !revision &&
      (dirty || editing || cover?.candidate_id !== draft.cover?.candidate_id || selected !== reference)
    )
      setModal("close");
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
      {step > 0 && (
        <Button disabled={editing || locked || invalid} onClick={() => move(step - 1)}>
          ← {t("norm.back")}
        </Button>
      )}
      <Button
        data-testid="norm-next"
        variant="primary"
        disabled={step === 5 ? !canApply : invalid || editing || locked || !!parts.cover?.nested || !!parts.cover?.busy}
        onClick={() => (step === 5 ? setModal("apply") : move(step + 1))}
      >
        {step === 5
          ? t("norm.apply")
          : step === 0
            ? selected === "none"
              ? t("norm.local")
              : t("norm.useEdition")
            : t("norm.next") + " →"}
      </Button>
    </>
  );
  const issues = [...((found ?? album)?.errors ?? []), ...(names.data?.errors ?? [])];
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
                : t("norm.count", { n: total })}
          </div>
          {footer}
        </div>
      }
    >
      <div ref={root} className="norm-layout" inert={locked}>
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
            {stages.map((k, i) => (
              <button
                disabled={invalid || editing || !!revision || !!parts.cover?.nested}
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
            {t("norm.stage", { n: step + 1 })} · {remote ? reference : t("norm.local")}
          </small>
          <h2>{t(stages[step]!)}</h2>
          <p>
            {t(
              (
                [
                  "norm.identityHint",
                  "norm.artistHint",
                  "norm.albumHint",
                  "norm.trackHint",
                  "norm.artHint",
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
              {!invalid && unavailable && <Alert tone="warn">{t("metadata.unavailable")}</Alert>}
              {remote && names.data?.chosen && names.data.chosen !== reference && (
                <Alert tone="warn">{t("metadata.different")}</Alert>
              )}
              {!invalid && !!unresolved.length && !busy && (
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
              {issues.length > 0 && (
                <details>
                  <summary>
                    {t("norm.providerIssues")} ({issues.length})
                  </summary>
                  {issues.map((v, i) => (
                    <p key={i}>
                      {SOURCE_NAME[v.source as keyof typeof SOURCE_NAME] ?? v.source} · {t.msg(v.error)}
                    </p>
                  ))}
                </details>
              )}
              {(lookup.error || fill.error || names.error || matrix.error) && (
                <Alert tone="error">
                  {(lookup.error ?? fill.error ?? names.error ?? matrix.error)?.message}{" "}
                  <Button
                    onClick={() => {
                      setRefresh((v) => v + 1);
                      apply.reset();
                    }}
                  >
                    {t("norm.retry")}
                  </Button>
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
                  {draft.reviewNames && <Alert tone="warn">{t("norm.reviewAgain")}</Alert>}
                  {step === 0 && (
                    <Identify
                      album={data}
                      busy={busy}
                      result={found ?? album}
                      selected={selected}
                      select={setSelected}
                      search={(term) => {
                        if (term === search) void lookup.refetch();
                        else setSearch(term);
                      }}
                    />
                  )}
                  {step === 1 && (
                    <AlbumArtists
                      albumId={id}
                      edits={credits}
                      onChange={(v) => update({ credits: v, reviewNames: false })}
                      onEditingChange={setEditing}
                      suggestions={lang?.artist_credits}
                      disabled={locked}
                    />
                  )}
                  {(step === 2 || step === 3) && (
                    <FieldReview
                      key={step}
                      scope={step === 2 ? "album" : "track"}
                      tracks={data.tracks}
                      proposals={proposals}
                      choices={choices}
                      setChoices={(v) => update({ choices: v })}
                      precision={ctx.precision}
                    />
                  )}
                  {step === 4 && !art && (
                    <div className="norm-card space-y-3">
                      <Cover albumId={id} has={!!data.album.cover} size={256} px={180} />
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
                      <CoverReview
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
                    <MatrixReview data={matrix.data} tracks={data.tracks} albumKeys={ctx.schema.album} />
                  )}
                </>
              )}
            </>
          )}
        </div>
      </div>
      <Dialog
        open={!!modal}
        onClose={() => setModal(null)}
        busy={locked}
        testId="norm-confirm"
        title={t(
          modal === "restart"
            ? "norm.restart"
            : modal === "apply"
              ? "norm.apply"
              : modal === "change"
                ? "norm.change"
                : "norm.exit",
        )}
        footer={
          <>
            <Button onClick={() => setModal(null)}>{t("norm.back")}</Button>
            {modal === "close" ? (
              <>
                <Button disabled={locked} onClick={() => (saved ? save.mutate("discard") : close())}>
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
                  modal === "restart"
                    ? save.mutate("restart")
                    : modal === "apply"
                      ? apply.mutate()
                      : change(target, selected)
                }
              >
                {t(modal === "restart" ? "norm.restart" : modal === "apply" ? "norm.apply" : "norm.change")}
              </Button>
            )}
          </>
        }
      >
        <p>
          {t(
            modal === "restart"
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
            {t("norm.count", { n: total })} · {reference === "none" ? t("norm.local") : reference}
          </p>
        )}
        {error && <Alert tone="error">{error.message}</Alert>}
      </Dialog>
    </Dialog>
  );
}
