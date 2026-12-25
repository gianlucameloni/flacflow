import { useReviewExit } from "../hooks/useReviewExit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { CreditEdit } from "../api/artistCredits";
import type { ReviewCommit, ReviewContext } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { MetadataPreview } from "./MetadataPreview";
import { AlbumArtists } from "./AlbumArtists";
import { compose } from "./albumCreditDraft";
import { CoverReview } from "./CoverReview";
import { IntlTitlesReview } from "./IntlTitlesReview";
import { OnlineFillReview } from "./OnlineFillReview";
import { type Parts, type ReviewFilter, type ReviewKind, sections } from "./reviewDraft";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Segmented } from "./ui/Tabs";
import { ReviewFooter } from "./reviewFooter";

export type { ReviewKind } from "./reviewDraft";
export const isReviewKind = (k: unknown): k is ReviewKind => sections.some((kind) => kind === k);
const filters = ["identity", "artists", "missing", "conflicts", "international", "art", "all"] as const;
const bodies = { online_fill: OnlineFillReview, intl_titles: IntlTitlesReview, cover: CoverReview };
const sectionOf = (filter: ReviewFilter) => filter === "artists" ? "artists" : filter === "international" ? "intl_titles" : filter === "art" ? "cover" : "online_fill";

interface Props {
  albumId: number;
  kind: ReviewKind;
  onClose: () => void;
  release?: string;
  field?: string;
  mode?: string;
}

export function ReviewPanel(props: Props) {
  return <AlbumDraft key={props.albumId} {...props} />;
}

function AlbumDraft({ albumId, kind, onClose, release: initialRelease, field, mode }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const album = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), staleTime: Infinity });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, refetchInterval: 1500 });
  const target: ReviewFilter = kind === "artists" ? "artists" : kind === "cover" ? "art" : kind === "intl_titles" ? "international" : mode === "validate" ? "conflicts" : "missing";
  const [previousTarget, setPreviousTarget] = useState(target);
  const [filter, setFilter] = useState<ReviewFilter>(target);
  const [loaded, setLoaded] = useState<ReviewKind[]>([kind]);
  // A second link to this album should switch tabs without unmounting the draft.
  if (previousTarget !== target) {
    setPreviousTarget(target);
    setFilter(target);
    if (!loaded.includes(kind)) setLoaded([...loaded, kind]);
  }
  const [parts, setParts] = useState<Parts>({});
  const [release, setRelease] = useState(initialRelease ?? "");
  const [changed, setChanged] = useState(false);
  const [prompt, setConfirm] = useState<"apply" | "identity" | "discard" | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const [creditEdits, setCreditEdits] = useState<CreditEdit[]>([]);
  const [editing, setEditing] = useState(false);
  const [creditContext, setCreditContext] = useState<ReviewContext>();
  const first = kind === "artists" ? creditContext : parts[kind];
  const [revision, setRevision] = useState<string>();
  if (!revision && first?.review_revision) setRevision(first.review_revision);
  const saved = first?.saved_release;
  const online = parts.online_fill;
  const intl = parts.intl_titles;
  const cover = parts.cover?.cover;
  const explicit = release && release !== "none" ? release : undefined;
  const reference = explicit ?? online?.chosen ?? undefined;
  const edits = online?.edits ?? [];
  const names = intl?.intl_edits ?? [];
  const overlap = creditEdits.some((credit) => [...edits, ...names].some((edit) =>
    credit.tag === edit.tag && credit.track_ids.some((id) => edit.track_ids.includes(id))));
  const count = edits.length + names.length + creditEdits.length + Number(!!cover);
  const affected = cover ? album.data?.tracks.length ?? 0 : new Set([...edits, ...names, ...creditEdits].flatMap((edit) => edit.track_ids)).size;
  const hidden = filter === "all" ? intl?.hidden ?? 0 : count - (filter === "artists" ? creditEdits.length : filter === "art" ? Number(!!cover) : filter === "international" ? names.length - (intl?.hidden ?? 0)
    : filter === "identity" ? 0 : edits.filter((edit) => !!edit.replace === (filter === "conflicts")).length);
  const values = Object.values(parts);
  const stale = !!(creditContext && creditContext.review_revision !== revision) || values.some((p) => p.review_revision && p.review_revision !== revision);
  const mismatch = !!(reference && names.length && intl?.chosen && intl.chosen !== reference);
  const reviewFirst = !!(hidden || creditEdits.length || edits.some((edit) => edit.replace) || intl?.replacements || cover);
  const dirty = editing || !!creditEdits.length || values.some((part) => part.edited);
  const exit = useReviewExit(dirty, "metadata", onClose);
  const confirm = exit.pending ? "discard" : prompt;
  const cancelConfirm = () => exit.pending ? exit.stay() : setConfirm(null);
  const unavailable = values.some((p) => p.unavailable_release) ||
    (!!explicit && !values.some((p) => p.chosen === explicit) && !values.some((p) => p.busy));
  const nested = values.some((p) => p.nested);
  const exporting = runs.data?.some((run) => run.status === "running");
  const save = useMutation({
    mutationFn: (body: ReviewCommit) => api.metadataApply(albumId, body),
    onSuccess: (result) => {
      void qc.invalidateQueries({ predicate: (q) => !["online-fill", "intl-titles", "cover-search", "cover-probe", "edition-evidence"].includes(String(q.queryKey[0])) });
      toastUndoable(qc, result, t("metadata.applied"));
      onClose();
    },
  });
  const blocked = !revision || editing || overlap || stale || unavailable || save.isPending || exporting || !runs.isSuccess ||
    loaded.some((k) => k === "artists" ? !creditContext : !parts[k] || parts[k]?.busy);
  const choose = (id: string) => {
    if (release !== id) {
      setChanged(true);
      setRelease(id);
      save.reset();
    }
  };
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const body: ReviewCommit = { revision: revision ?? "", release: reference, save_identity: !!explicit, edits, intl_edits: names, cover, credit_edits: creditEdits.length ? creditEdits : undefined };
  const submit = (identity: boolean) => {
    if (blocked || !revision || (!identity && mismatch)) return;
    save.mutate(identity ? { revision, release: reference, save_identity: true, edits: [], intl_edits: [] } : body);
  };
  const close = () => {
    if (save.isPending) return;
    if (confirm) return cancelConfirm();
    const back = root.current?.querySelector<HTMLButtonElement>('[data-testid="edition-cancel"], [data-testid="cover-compare-back"]');
    if (back) return back.click();
    if (revision && dirty) setConfirm("discard");
    else onClose();
  };
  const action = explicit ? "metadata.both" : "metadata.commit";
  const footer = (
    <div className="flex w-full flex-wrap items-center justify-end gap-2 text-sm">
      {save.error && <div role="alert" className="basis-full text-red-700 dark:text-red-300">{save.error.message}</div>}
      {exporting && <span role="status">{t("onlineFill.exportRunning")}</span>}
      {revision && !nested && <span role="status" className="mr-auto text-xs">{t("metadata.summary", { n: count, tracks: affected, hidden })}</span>}
      {!nested && <Button onClick={close} disabled={save.isPending} data-testid="review-close">{t("common.close")}</Button>}
      {!nested && <div ref={setSlot} className="contents" />}
      {revision && !nested && <>
        {!!reference && reference !== saved && <Button disabled={blocked} data-testid="review-save-identity" onClick={() => count || dirty ? setConfirm("identity") : submit(true)}>{t("metadata.save")}</Button>}
        <Button variant="primary" data-testid="review-apply" disabled={!count || blocked || mismatch} onClick={() => reviewFirst ? setConfirm("apply") : submit(false)}>
          {t(reviewFirst ? "metadata.review" : action, { n: count })}
        </Button>
      </>}
    </div>
  );
  return (
    <Dialog enterPrimary={!!revision} open onClose={close} busy={save.isPending} title={album.data ? albumTitle(album.data.album) : t(kind === "cover" ? "coverSearch.title" : kind === "intl_titles" ? "intlReview.title" : "metadata.title")}
      subtitle={revision ? [saved ? t("metadata.saved") + " · " + saved : t("metadata.absent"), explicit ? t("metadata.draft") + " · " + explicit : ""].filter(Boolean).join(" / ") : t("metadata.title")}
      size="full" className="intl-name-dialog" testId="review-panel" dataKind={kind}
      headerAside={!nested && <Segmented buttons size="sm" label={t("metadata.title")} value={filter} onChange={(tab) => {
        if ((tab === "artists" || tab === "all") && !loaded.includes("artists")) setLoaded((previous) => [...previous, "artists"]);
        setFilter(tab);
        root.current?.closest("[data-dialog-body]")?.scrollTo(0, 0);
      }} items={filters.map((value) => ({ value, label: t(`metadata.${value}`), disabled: save.isPending || editing, testId: `review-${value}` }))} />}
      footer={!nested && footer}>
      <ReviewFooter value={slot}><div ref={root} className="space-y-4" inert={save.isPending}>
        {editing && <p className="text-sm" role="status">{t("credits.open")}</p>}
        {overlap && <Alert tone="warn">{t("credits.overlap")}</Alert>}
        {stale && <Alert tone="error">{t("metadata.stale")}</Alert>}
        {unavailable && <Alert tone="warn">{t("metadata.unavailable")}</Alert>}
        {mismatch && <Alert tone="warn">{t("metadata.different")}</Alert>}
        {changed && revision && <p role="status" className="text-sm text-amber-700 dark:text-amber-300">{t("metadata.changed")}</p>}
        {revision && !nested && count > 0 && <MetadataPreview albumId={albumId} body={body} />}
        {sections.map((key) => {
          if (key === "artists") return loaded.includes(key) || filter === "all" ? (
            <div key={key} hidden={nested || (filter !== "artists" && filter !== "all")}>
              <AlbumArtists albumId={albumId} edits={creditEdits} onChange={setCreditEdits} onEditingChange={setEditing} onContext={setCreditContext} suggestions={intl?.artistSuggestions} disabled={save.isPending} />
            </div>
          ) : null;
          const Body = bodies[key];
          const visible = filter === "all" || sectionOf(filter) === key;
          const ready = loaded.includes(key);
          return <div key={key} inert={editing} hidden={!visible || (nested && !parts[key]?.nested)}>
            {ready ? <Body albumId={albumId} onClose={onClose} mode={mode} field={field} release={release} choose={choose}
              setParts={setParts} changed={changed} filter={filter} otherEdits={!!creditEdits.length || values.some((part) => part !== parts[key] && (part.edited || part.edits?.length || part.cover))} />
              : <div className="space-y-2 rounded-panel border border-zinc-200 p-4 text-sm dark:border-zinc-700">
                <p>{t("metadata.load")}</p>
                <Button data-testid={`review-load-${key}`} onClick={() => setLoaded((prev) => [...prev, key])}>
                  {t("metadata.lookup")} · {t(key === "online_fill" ? "metadata.identity" : key === "cover" ? "metadata.art" : "metadata.international")}
                </Button>
              </div>}
          </div>;
        })}
      </div></ReviewFooter>
      <Dialog open={!!confirm} onClose={cancelConfirm} busy={save.isPending} destructive title={t(confirm === "discard" ? "metadata.discard" : confirm === "identity" ? "metadata.save" : "metadata.preview")}
        testId="review-confirmation" footer={<>
          <Button onClick={cancelConfirm} disabled={save.isPending}>{t("metadata.back")}</Button>
          <Button variant="primary" data-testid="review-confirm" disabled={confirm !== "discard" && (blocked || (confirm === "apply" && mismatch))}
            onClick={() => confirm === "discard" ? exit.leave() : submit(confirm === "identity")}>{t("metadata.confirm")}</Button>
        </>}>
        {confirm === "identity" ? <p>{t("metadata.savedOnly")} {reference}</p> : confirm === "apply" && <>
          <p>{t("metadata.undo")}</p>
          {explicit && <p>{t("metadata.draft")} · {explicit}</p>}
          <ul className="divide-y divide-zinc-200 text-sm dark:divide-zinc-700">
            {[...edits, ...names].map((e, i) => <li key={i} className="py-2 wrap-anywhere">
              <strong>{e.tag}{i >= edits.length ? "_INTL" : ""}</strong> · {t("count.track", { n: e.track_ids.length })} · {Array.isArray(e.value) ? e.value.join(" / ") : e.value}
              {"replace" in e && e.replace && <span> · {t("metadata.replace")}</span>}
              {"source" in e && e.source && <span> · {e.source}</span>}
            </li>)}
            {creditEdits.map((edit, i) => <li key={i} className="py-2 wrap-anywhere">
              <strong>{edit.tag}</strong> · {t("count.track", { n: edit.track_ids.length })} · {edit.original} → {compose(edit)}
              {edit.international.some(Boolean) && <div>{compose(edit, edit.international)}</div>}
              {edit.replace_plural && <div>{t("credits.replacePlural")}</div>}
            </li>)}
            {cover && <li className="py-2">{t("metadata.summaryCover")} · {cover.provider}</li>}
          </ul>
        </>}
        {save.error && <Alert tone="error">{save.error.message}</Alert>}
      </Dialog>
    </Dialog>
  );
}
