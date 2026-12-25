import { useEditionMarkets } from "./EditionMarkets";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CloudDownload, Columns2, Search } from "lucide-react";
import { type FormEvent, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import type { IntlRelease, OnlineFillDiff, OnlineFillField } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, useT } from "../i18n";
import { type ReviewBodyProps, useDraftPart } from "./reviewDraft";
import { EditionMatch, type EditionComparison } from "./EditionMatch";
import { SettingsLink } from "./SettingsLink";
import { RT } from "./reviewTable";
import { toast } from "./Toast";
import { MatchReasons, SOURCE_NAME, ReleaseSummary, releaseLabel } from "./intlShared";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";
import { ReviewFooter } from "./reviewFooter";

/**
 * Body of the `online_fill` review (DESIGN 18.19): the tags the album lacks, proposed from the release the sources say
 * is this album. The match stays simple: the release with its two checks, «Is this your album? Use it / pick another»
 * when it is not certain, a search box when nothing matched. One row per field: `field | current | proposed | source |
 * checkbox`; only certain values start ticked and a genre never does. Nothing is written until «Apply selected».
 */
export function OnlineFillReview({ albumId, onClose, release, field, mode, choose: setRelease, changed, filter, setParts }: ReviewBodyProps) {
  const slot = useContext(ReviewFooter);
  const t = useT();
  const qc = useQueryClient();
  const [albumQuery, setAlbumQuery] = useState("");
  const [countQuery, setCountQuery] = useState("");
  const [idQuery, setIdQuery] = useState("");
  const [edited, setEdited] = useState(false);
  const [rejected, setRejected] = useState<string>();
  const input = useRef<HTMLInputElement>(null);
  const [comparison, setComparison] = useState<EditionComparison | null>(null);
  const compareButton = useRef<HTMLButtonElement>(null);
  const compareOnlineButton = useRef<HTMLButtonElement>(null);
  const restoreCompareFocus = useRef<EditionComparison | null>(null);
  const [editionRef, setEditionRef] = useState("");
  const [qText, setQText] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [replace, setReplace] = useState<Record<string, boolean>>({});
  const editionMode = release !== "" && editionRef === release;
  const lookupMode = editionMode ? "edition" : "validate";

  const q = useQuery({
    queryKey: ["online-fill", albumId, submittedQ, release, lookupMode],
    queryFn: () => api.onlineFill(albumId, submittedQ, release, lookupMode),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    placeholderData: (prev, pq) => (pq && pq.queryKey[2] === submittedQ && pq.queryKey[3] === release && pq.queryKey[4] === lookupMode ? prev : undefined),
  });
  const tracks = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, gcTime: 0 });
  const exporting = (runs.data ?? []).some((r) => r.status === "running");
  const trackCount = tracks.data?.tracks.length ?? 0;
  const dismissed = rejected === release;
  const data = dismissed ? undefined : q.data;
  const busy = q.isFetching;
  const unavailable = !!(release && release !== "none" && data && data.chosen !== release);

  // the field the finding was for goes first
  const fields = useMemo(() => {
    const all = data?.fields ?? [];
    const f = field?.toUpperCase();
    return f ? [...all.filter((x) => x.tag === f), ...all.filter((x) => x.tag !== f)] : all;
  }, [data, field]);

  // a new lookup starts the ticks again from what the server says is certain
  useEffect(() => {
    setChecked(Object.fromEntries(fields.map((f) => [f.tag, f.ticked && !editionMode && !changed && (!field || field.toUpperCase() === f.tag) && mode !== "validate"])));
  }, [fields, editionMode, field, mode, changed]);

  // the «looks different» rows: never ticked by default, a new lookup clears them
  const differs = useMemo(() => data?.differs ?? [], [data]);
  useEffect(() => {
    setReplace({});
  }, [differs]);

  const selected = fields.filter((f) => checked[f.tag]);
  const replaced = differs.filter((f) => replace[f.tag]);
  const nSelected = selected.length + replaced.length;
  const edits = [
    ...selected.map((f) => ({ tag: f.tag, value: f.value, track_ids: f.track_ids, source: f.source, expected: f.expected, release: f.release, proposal_id: f.proposal_id })),
    ...replaced.map((f) => ({ tag: f.tag, value: f.value, track_ids: f.track_ids, source: f.source, replace: true, expected: f.expected, release: f.release, proposal_id: f.proposal_id })),
  ];
  useDraftPart(setParts, "online_fill", {
    review_revision: q.data?.review_revision, saved_release: q.data?.saved_release, unavailable_release: data?.unavailable_release,
    chosen: data?.confirmed ? data.chosen : null, edits, busy: busy || unavailable || dismissed, edited, nested: !!comparison,
  });
  const apply = useMutation({
    mutationFn: () =>
      api.onlineFillApply(albumId, [
        ...selected.map((f) => ({ tag: f.tag, value: f.value, track_ids: f.track_ids, source: f.source, expected: f.expected })),
        ...replaced.map((f) => ({ tag: f.tag, value: f.value, track_ids: f.track_ids, source: f.source, replace: true, expected: f.expected })),
      ], editionMode ? editionRef : undefined),
    onSuccess: (r) => {
      void qc.invalidateQueries({ predicate: (x) => x.queryKey[0] !== "online-fill" });
      toastUndoable(qc, r, t("onlineFill.applied", { n: r.tags_written }));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });

  const submitSearch = (e: FormEvent) => {
    e.preventDefault();
    // Keep tracking parameters and user information out of workspace request logs.
    let product = idQuery.trim();
    if (/^https?:/i.test(product)) {
      try {
        const link = new URL(product);
        product = link.username || link.password ? "" : link.origin + link.pathname;
      } catch {
        product = "";
      }
      if (!product) {
        toast(t("be.edition.invalid_release"), "error");
        return;
      }
    }
    const query = albumQuery || countQuery || product
      ? [["artist", qText], ["album", albumQuery], ["tracks", countQuery], ["id", product]].filter(([, value]) => value?.trim()).map(([key, value]) => key + ":" + value?.trim().replaceAll("|", " ")).join("|")
      : qText.trim();
    setRejected(undefined);
    setEditionRef("");
    const next = q.data?.chosen || q.data?.saved_release || release ? "none" : "";
    setRelease(next);
    if (query === submittedQ && next === release && !editionMode) void q.refetch();
    setSubmittedQ(query);
  };

  const { controls: marketControls, list: candidates } = useEditionMarkets(
    [...new Map(data?.release_candidates.map((r) => [r.id, r]) ?? []).values()], data?.chosen, { resultsAt: q.dataUpdatedAt });
  const chosen: IntlRelease | undefined = candidates.find((r) => r.id === data?.chosen);
  const sourcesAsked = (data?.asked ?? []).join(", ");

  useEffect(() => {
    if (!comparison && !busy && restoreCompareFocus.current) {
      const opener = restoreCompareFocus.current === "online" ? compareOnlineButton : compareButton;
      restoreCompareFocus.current = null;
      opener.current?.focus();
    }
  }, [comparison, busy]);

  const closeComparison = () => {
    restoreCompareFocus.current = comparison;
    setComparison(null);
  };

  if (comparison && data) {
    return (
      <EditionMatch
        albumId={albumId}
        comparison={comparison}
        candidates={candidates}
        matched={chosen}
        confirmed={data.confirmed}
        workspace={tracks.data}
        workspaceError={tracks.error?.message}
        onChoose={(id) => {
          setEditionRef(id);
          setRelease(id);
          closeComparison();
        }}
        onClose={closeComparison}
      />
    );
  }

  const actions = <>
    {exporting && (
      <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="of-export-running">
        {t("onlineFill.exportRunning")}
      </p>
    )}
    <div className="flex flex-wrap justify-end gap-2">
      {apply.error && editionMode && (
        <Button disabled={busy} onClick={() => { apply.reset(); void q.refetch(); }}>{t("export.regeneratePreview")}</Button>
      )}
      <Button variant="primary" icon={CloudDownload} disabled={nSelected === 0 || busy || apply.isPending || unavailable || exporting} onClick={() => apply.mutate()} data-testid="of-apply">
        {t("onlineFill.apply", { n: nSelected })}
      </Button>
    </div>
  </>;
  return (
    <div className="flex min-h-full flex-col" data-testid="online-fill-review">
      <div className="flex-1 space-y-4">
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t(editionMode ? "edition.reviewFields" : "onlineFill.help")}</p>

        {!editionMode && marketControls}
        {q.isLoading && (
          <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status" data-testid="of-loading">
            <Spinner /> {t("onlineFill.loading")}
          </p>
        )}
        {q.error && <Alert tone="error">{q.error.message}</Alert>}
        {unavailable && <Alert tone="warn">{t("edition.chosenUnavailable")}</Alert>}

        {(data || dismissed || q.error) && (
          <>
            <section className="space-y-2 rounded-control border border-zinc-200 p-3 dark:border-zinc-700">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t(chosen && data?.confirmed ? data.review_revision && chosen.id !== data.saved_release ? "metadata.identified" : "edition.inUse" : "intlReview.matchedRelease")}</h3>
              {chosen ? (
                <>
                  <ReleaseSummary chosen={chosen} trackCount={trackCount} />
                  {data?.by_barcode && data.barcode && (
                    <p className="text-xs text-zinc-600 dark:text-zinc-300" data-testid="of-by-barcode">
                      {t("onlineFill.byBarcode", { code: data.barcode })}
                    </p>
                  )}
                  {!data?.confirmed && (
                    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="of-confirm">
                      <span className="font-medium">{t("onlineFill.isYourAlbum")}</span>
                      <Button size="sm" variant="primary" disabled={busy} onClick={() => setRelease(chosen.id)} data-testid="of-use-release">
                        {t("onlineFill.useIt")}
                      </Button>
                    </div>
                  )}
                  {candidates.length > 1 && !editionMode && (
                    <select
                      className="select text-xs"
                      value={data?.chosen ?? ""}
                      aria-label={t("onlineFill.pickAnother")}
                      data-testid="of-release-select"
                      disabled={busy}
                      onChange={(e) => setRelease(e.target.value)}
                    >
                      {candidates.map((r) => (
                        <option key={r.id} value={r.id}>
                          {releaseLabel(r, true)}
                        </option>
                      ))}
                    </select>
                  )}
                </>
              ) : (
                <p className="text-sm" data-testid="of-no-match">
                  {t("onlineFill.noMatch", { sources: sourcesAsked })}
                </p>
              )}
              {candidates.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  <Button ref={compareButton} size="sm" icon={Columns2} disabled={busy || apply.isPending} data-testid="compare-editions" onClick={() => setComparison("workspace")}>{t("edition.title")}</Button>
                  {candidates.length > 1 && (
                    <Button ref={compareOnlineButton} size="sm" icon={Columns2} disabled={busy || apply.isPending} data-testid="compare-online-editions" onClick={() => setComparison("online")}>{t("edition.onlinePairTitle")}</Button>
                  )}
                </div>
              )}
              {chosen && <Button size="sm" disabled={busy} onClick={() => { setRejected(release); input.current?.focus(); }} data-testid="of-none">{t("metadata.none")}</Button>}
              <form className="space-y-2" onSubmit={submitSearch}>
                <div className="flex flex-wrap gap-2">
                  <input ref={input} className="input min-w-0 flex-1 !py-1" value={qText} placeholder={t("intlReview.searchPlaceholder")} aria-label={t("intlReview.searchLabel")} data-testid="of-query" onChange={(e) => setQText(e.target.value)} />
                  <Button type="submit" size="sm" icon={Search} disabled={busy} data-testid="of-search">{t("intlReview.searchAgain")}</Button>
                </div>
                <details className="text-sm">
                  <summary className="cursor-pointer">{t("metadata.extended")}</summary>
                  <div className="mt-2 grid gap-2 sm:grid-cols-3">
                    <input className="input" placeholder={t("metadata.titleQuery")} aria-label={t("metadata.titleQuery")} value={albumQuery} onChange={(e) => setAlbumQuery(e.target.value)} />
                    <input className="input" type="number" min={1} placeholder={t("metadata.trackCount")} aria-label={t("metadata.trackCount")} value={countQuery} onChange={(e) => setCountQuery(e.target.value)} />
                    <input className="input" placeholder={t("metadata.identifier")} aria-label={t("metadata.identifier")} value={idQuery} onChange={(e) => setIdQuery(e.target.value)} />
                  </div>
                </details>
              </form>
              {data?.observed_tracks != null && <span className="text-xs">{t("metadata.counts", { observed: data.observed_tracks, declared: data.declared_tracks ?? "?" })}</span>}
              {!!data?.errors.length && (
                <ul className="text-xs text-amber-700 dark:text-amber-400" data-testid="of-errors">
                  {data.errors.map((e) => (
                    <li key={e.source}>{t("intlReview.sourceError", { source: SOURCE_NAME[e.source as keyof typeof SOURCE_NAME] ?? e.source, error: tMsg(e.error) })}</li>
                  ))}
                </ul>
              )}
              {data?.sources.discogs === "not_configured" && (
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  {t("intlReview.discogsHint")}{" "}
                  <SettingsLink search={{ tab: "albums", section: "online" }}>{t("intlReview.openSettings")}</SettingsLink>
                </p>
              )}
            </section>

            {busy && (
              <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
                <Spinner /> {t("onlineFill.loading")}
              </p>
            )}

            <div className={busy ? "opacity-60" : ""}>
              {(filter === "missing" || filter === "all" || (editionMode && !data?.review_revision)) && (fields.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className={RT.table} data-testid="of-rows">
                    <colgroup>
                      <col className="w-28" />
                      <col className="w-[24%]" />
                      <col />
                      <col className="w-36" />
                      <col className="w-16" />
                    </colgroup>
                    <thead className={RT.thead}>
                      <tr>
                        <th className={RT.th}>{t("onlineFill.colField")}</th>
                        <th className={RT.th}>{t("onlineFill.colCurrent")}</th>
                        <th className={RT.th}>{t("onlineFill.colProposed")}</th>
                        <th className={RT.th}>{t("onlineFill.colSource")}</th>
                        <th className={RT.th}>{t("onlineFill.colUse")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {fields.map((f) => (
                        <FieldRow key={f.tag} f={f} evidence={candidates.find((r) => r.id === f.release)} total={trackCount} first={field?.toUpperCase() === f.tag} checked={!!checked[f.tag]} editionMode={editionMode} onChange={(v) => { setEdited(true); setChecked((c) => ({ ...c, [f.tag]: v })); }} />
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                chosen && (
                  <p className="text-sm text-zinc-600 dark:text-zinc-300" data-testid="of-nothing">
                    {t("onlineFill.nothing")}
                  </p>
                )
              ))}
              {chosen && !data?.confirmed && (
                <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400" data-testid="of-confirm-hint">
                  {mode === "validate" ? t("onlineFill.unsureHint") : t("onlineFill.confirmFirst")}
                </p>
              )}
              {(filter === "conflicts" || filter === "all" || (editionMode && !data?.review_revision)) && chosen && data?.confirmed && (
                <section className="mt-4 space-y-2" data-testid="of-differs">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t(editionMode ? "edition.replaceFields" : "onlineFill.diffTitle")}</h3>
                  {differs.length > 0 ? (
                    <>
                      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t(editionMode ? "edition.replaceHelp" : "onlineFill.diffHelp")}</p>
                      <div className="overflow-x-auto">
                        <table className={RT.table} data-testid="of-diff-rows">
                          <colgroup>
                            <col className="w-28" />
                            <col className="w-[24%]" />
                            <col />
                            <col className="w-36" />
                            <col className="w-20" />
                          </colgroup>
                          <thead className={RT.thead}>
                            <tr>
                              <th className={RT.th}>{t("onlineFill.colField")}</th>
                              <th className={RT.th}>{t("onlineFill.colCurrent")}</th>
                              <th className={RT.th}>{t("onlineFill.colOnline")}</th>
                              <th className={RT.th}>{t("onlineFill.colSource")}</th>
                              <th className={RT.th}>{t("onlineFill.colReplace")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {differs.map((f) => (
                              <DiffRow key={f.tag} f={f} evidence={candidates.find((r) => r.id === f.release)} total={trackCount} checked={!!replace[f.tag]} editionMode={editionMode} onChange={(v) => { setEdited(true); setReplace((c) => ({ ...c, [f.tag]: v })); }} />
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  ) : (
                    <p className="text-sm text-zinc-600 dark:text-zinc-300" data-testid="of-no-diffs">
                      {t("metadata.unchecked")}
                    </p>
                  )}
                </section>
              )}
            </div>
          </>
        )}
      </div>
      {!q.data?.review_revision && (slot ? createPortal(actions, slot)
        : <div className="sticky -bottom-4 -mx-5 -mb-4 mt-3 space-y-1 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">{actions}</div>)}
    </div>
  );
}

function FieldRow({ f, evidence, total, first, checked, editionMode, onChange }: { f: OnlineFillField; evidence: IntlRelease | undefined; total: number; first: boolean; checked: boolean; editionMode: boolean; onChange: (v: boolean) => void }) {
  const t = useT();
  return (
    <tr className={`${RT.row} ${first ? RT.rowHighlight : ""}`} data-testid="of-row" data-tag={f.tag} data-first={first ? "1" : "0"}>
      <td data-cell-role="name" className="whitespace-nowrap px-3 py-2 text-xs text-zinc-600 dark:text-zinc-300">
        <span className="font-mono">{f.tag}</span>
        {editionMode && <EditionDateContext tag={f.tag} />}
        {f.scope === "tracks" && <div className="tabular-nums">{t("onlineFill.onTracks", { n: f.track_ids.length, total })}</div>}
      </td>
      <td data-label={t("onlineFill.colCurrent")} className={RT.td} data-testid="of-current">
        {f.current.length > 0 ? f.current.join(" / ") : <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("onlineFill.empty")}</span>}
      </td>
      <td data-label={t("onlineFill.colProposed")} className={RT.td}>
        <div className="font-medium" data-testid="of-value">
          {f.value}
        </div>
        {f.level === "hint" && <div className="text-xs text-zinc-500 dark:text-zinc-400">{t("onlineFill.hintNote")}</div>}
        {f.level === "group" && !editionMode && <div className="text-xs text-zinc-500 dark:text-zinc-400">{t("onlineFill.groupNote")}</div>}
      </td>
      <td data-label={t("onlineFill.colSource")} className={RT.td}>
        <Badge className="max-w-full !whitespace-normal wrap-anywhere" tone={f.level === "hint" ? "neutral" : "info"} data-testid="of-source" data-source={f.source}>
          {SOURCE_NAME[f.source]}
          {f.level === "hint" ? ` · ${t("onlineFill.hint")}` : ""}
        </Badge>
        <MatchReasons reasons={f.reasons} />
        {evidence && <div className="text-xs text-zinc-500 dark:text-zinc-400 [overflow-wrap:anywhere]" title={releaseLabel(evidence, true)}>
          {[evidence.date?.slice(0, 4), evidence.country, evidence.catno].filter(Boolean).join(" · ")}
        </div>}
      </td>
      <td data-cell-role="check" className={RT.td}>
        <input type="checkbox" checked={checked} aria-label={t("onlineFill.selectRow", { tag: f.tag })} data-testid="of-check" onChange={(e) => onChange(e.target.checked)} />
      </td>
    </tr>
  );
}

function DiffRow({ f, evidence, total, checked, editionMode, onChange }: { f: OnlineFillDiff; evidence: IntlRelease | undefined; total: number; checked: boolean; editionMode: boolean; onChange: (v: boolean) => void }) {
  const t = useT();
  return (
    <tr className={RT.row} data-testid="of-diff-row" data-tag={f.tag} data-severity={f.severity}>
      <td data-cell-role="name" className="whitespace-nowrap px-3 py-2 text-xs text-zinc-600 dark:text-zinc-300">
        <span className="font-mono">{f.tag}</span>
        {editionMode && <EditionDateContext tag={f.tag} />}
        {f.scope === "tracks" && <div className="tabular-nums">{t("onlineFill.differsOnTracks", { n: f.track_ids.length, total })}</div>}
      </td>
      <td data-label={t("onlineFill.colCurrent")} className={RT.td} data-testid="of-diff-current">
        {f.current.join(" / ")}
      </td>
      <td data-label={t("onlineFill.colOnline")} className={RT.td}>
        <div className="font-medium" data-testid="of-diff-value">
          {f.value}
        </div>
        <div className="flex items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400" data-testid="of-diff-reason">
          <Badge tone={f.severity === "warn" ? "warn" : "neutral"}>{t(`onlineFill.severity.${f.severity}`)}</Badge> {t(`onlineFill.reason.${f.reason}`)}
        </div>
      </td>
      <td data-label={t("onlineFill.colSource")} className={RT.td}>
        <Badge tone="info" data-source={f.source}>
          {SOURCE_NAME[f.source]}
        </Badge>
        <MatchReasons reasons={f.reasons} />
        {evidence && <div className="text-xs text-zinc-500 dark:text-zinc-400 [overflow-wrap:anywhere]" title={releaseLabel(evidence, true)}>
          {[evidence.date?.slice(0, 4), evidence.country, evidence.catno].filter(Boolean).join(" · ")}
        </div>}
      </td>
      <td data-cell-role="check" className={RT.td}>
        <input type="checkbox" checked={checked} aria-label={t("onlineFill.replaceRow", { tag: f.tag })} data-testid="of-diff-check" onChange={(e) => onChange(e.target.checked)} />
      </td>
    </tr>
  );
}

function EditionDateContext({ tag }: { tag: string }) {
  const t = useT();
  if (tag !== "DATE" && tag !== "ORIGINALDATE") return null;
  return <div>{t(tag === "DATE" ? "edition.releaseDate" : "edition.originalDate")}</div>;
}
