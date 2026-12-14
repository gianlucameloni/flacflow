import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SettingsLink } from "./SettingsLink";
import { ChevronRight, Languages, Search } from "lucide-react";
import { type FormEvent, Fragment, useEffect, useId, useMemo, useState } from "react";
import { api } from "../api/client";
import type { IntlField, IntlRelease, TrackRow } from "../api/types";
import { hasCjk } from "../grid/intl";
import { lookup } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, useT } from "../i18n";
import type { ReviewBodyProps } from "./ReviewPanel";
import { artistCreditReview, emptyArtistCreditDraft, IntlArtistCredits } from "./IntlArtistCredits";
import { IntlExportedTags, IntlExportPreview } from "./IntlExportPreview";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { SOURCE_NAME, SourceChip, chipText, initial, listedFields, recommendation, ReleaseSummary, releaseLabel, rowKey, titleSources, toEdit, type RowState } from "./intlShared";
import { Spinner } from "./ui/Spinner";

function trackNumber(t: TrackRow | undefined, multiDisc: boolean): string {
  if (!t) return "";
  const n = parseInt(lookup(t.tags, "TRACKNUMBER")?.[0] ?? "", 10);
  const d = parseInt(lookup(t.tags, "DISCNUMBER")?.[0] ?? "", 10) || t.suggested_disc || 1;
  if (Number.isNaN(n)) return "";
  return multiDisc ? `${d}-${n}` : String(n);
}

/**
 * Body of the `intl_titles` review (DESIGN 18.10): look the English / Latin names of the artist, album and titles up
 * (MusicBrainz, Discogs with a token) and choose which ones to store as the `*_INTL` tags, as one undoable change.
 * Nothing is written until «Apply selected». The dialog closes after a successful apply (the undoable toast says what was written).
 */
export function IntlTitlesReview({ albumId, onClose, release: initialRelease }: ReviewBodyProps) {
  const t = useT();
  const qc = useQueryClient();
  const [release, setRelease] = useState(initialRelease ?? "");
  const [qText, setQText] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [rows, setRows] = useState<Record<string, RowState>>({});
  const [artistMode, setArtistMode] = useState<"whole" | "individual">();
  const [artistDraft, setArtistDraft] = useState(emptyArtistCreditDraft);
  const [openPreviews, setOpenPreviews] = useState<Record<string, boolean>>({});
  const previewPrefix = useId();

  const q = useQuery({
    queryKey: ["intl-titles", albumId, submittedQ, release],
    queryFn: () => api.intlTitles(albumId, submittedQ, release),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    // after «Apply» the same lookup is asked again (the server remembers it): keep the table while it does
    placeholderData: (prev, pq) => (pq && pq.queryKey[2] === submittedQ && pq.queryKey[3] === release ? prev : undefined),
  });
  const tracks = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const runs = useQuery({ queryKey: ["export-runs-busy"], queryFn: api.exportRuns, gcTime: 0 });
  const exporting = (runs.data ?? []).some((r) => r.status === "running");
  const data = q.data;
  // a value already in Latin script has nothing to translate: not listed (unless it has a stored international value)
  const allFields = data?.fields;
  const fields = useMemo(() => listedFields(allFields), [allFields]);
  const artistCredits = useMemo(() => (data?.artist_credits ?? []).filter((c) => hasCjk(c.original) || c.international.some(Boolean)), [data?.artist_credits]);
  const creditReview = artistCreditReview(artistCredits, artistDraft);
  const hasSplit = artistCredits.some((c) => c.separators.length > 0);
  const individual = (artistMode ?? (hasSplit ? "individual" : "whole")) === "individual";
  const visibleFields = (fields ?? []).filter((f) => !individual || (f.tag !== "ARTIST" && f.tag !== "ALBUMARTIST"));
  const artistEdits = individual ? creditReview.edits : [];
  const hidden = (allFields?.length ?? 0) - (fields?.length ?? 0);
  const trackById = useMemo(() => new Map((tracks.data?.tracks ?? []).map((x) => [x.id, x] as const)), [tracks.data]);
  const trackCount = tracks.data?.tracks.length ?? 0;
  const multiDisc = useMemo(() => new Set((tracks.data?.tracks ?? []).map((x) => parseInt(lookup(x.tags, "DISCNUMBER")?.[0] ?? "", 10) || x.suggested_disc || 1)).size > 1, [tracks.data]);

  // a new lookup (or the same one after Apply) starts the rows again from what the data says
  useEffect(() => {
    if (fields) setRows(Object.fromEntries(fields.map((f) => [rowKey(f), initial(f)])));
    setOpenPreviews({});
  }, [fields]);
  useEffect(() => setArtistDraft(emptyArtistCreditDraft), [artistCredits]);

  const set = (f: IntlField, patch: Partial<RowState>) => setRows((r) => ({ ...r, [rowKey(f)]: { ...(r[rowKey(f)] ?? initial(f)), ...patch } }));
  const stateOf = (f: IntlField): RowState => rows[rowKey(f)] ?? initial(f);
  const typed = (f: IntlField, value: string) => set(f, { value, checked: value.trim() !== "" ? true : !!f.existing });

  /** Is the row part of the Apply: checked, and with a value to store or an existing one to remove */
  const selected = visibleFields.filter((f) => {
    const s = stateOf(f);
    return s.checked && (s.value.trim() !== "" || !!f.existing) && s.value.trim() !== (f.existing ?? "");
  });

  const edits = [...selected.map((f) => toEdit(f, stateOf(f).value)), ...artistEdits];
  const trackLabel = (id: number) => {
    const track = trackById.get(id);
    if (!track) return `#${id}`;
    return [trackNumber(track, multiDisc), lookup(track.tags, "TITLE")?.[0] ?? track.filename].filter(Boolean).join(". ");
  };
  const previewFor = (tag: IntlField["tag"], track_ids: number[], name: string, hasAlternate: boolean) => (
    <IntlExportPreview albumId={albumId} name={name} body={{ tag, track_ids, edits }} trackLabel={trackLabel} hasAlternate={hasAlternate} />
  );

  const apply = useMutation({
    mutationFn: () => api.intlApply(albumId, edits),
    onSuccess: (r) => {
      void qc.invalidateQueries({ predicate: (x) => x.queryKey[0] !== "intl-titles" });
      toastUndoable(qc, r, t("intlReview.applied", { n: r.tags_written }));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  const keep = useMutation({
    mutationFn: () => api.dismissFinding(albumId, "intl_titles"),
    onSuccess: () => {
      void qc.invalidateQueries();
      toast(t("intlReview.kept"));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });

  const submitSearch = (e: FormEvent) => {
    e.preventDefault();
    if (qText.trim() === submittedQ) void q.refetch();
    else setSubmittedQ(qText.trim());
  };

  const acceptAll = () => setRows(Object.fromEntries((fields ?? []).map((f) => [rowKey(f), recommendation(f) && !f.existing ? initial(f) : (rows[rowKey(f)] ?? initial(f))])));
  const clearAll = () => {
    setRows((r) => Object.fromEntries(Object.entries(r).map(([k, s]) => [k, { ...s, checked: false }])));
    setArtistDraft(emptyArtistCreditDraft);
  };

  const chosen: IntlRelease | undefined = data?.release_candidates.find((r) => r.id === data.chosen);
  const noMatch = !!data && (fields ?? []).every((f) => f.candidates.length === 0);
  const sourcesAsked = titleSources(data?.sources);
  const albumFields = visibleFields.filter((f) => f.tag !== "TITLE");
  const order = ["ALBUMARTIST", "ALBUM", "ARTIST"];
  albumFields.sort((a, b) => order.indexOf(a.tag) - order.indexOf(b.tag));
  const titleFields = (fields ?? []).filter((f) => f.tag === "TITLE");
  const editCount = selected.length + artistEdits.length;
  const busy = q.isFetching;
  // the chosen release has no Latin track titles at all (and nothing else recommends any): say so once instead of a column of empty suggestions
  const noLatinTracks = !!chosen && chosen.provides?.tracks === 0 && titleFields.length > 0 && titleFields.every((f) => f.recommended === null && !f.candidates.some((c) => c.release));

  const fieldRow = (f: IntlField, label: string, index: number) => {
    const s = stateOf(f);
    const key = rowKey(f);
    const open = !!openPreviews[key];
    const previewId = `${previewPrefix}-${f.tag === "TITLE" ? "track" : "album"}-${index}`;
    const stripe = index % 2 === 0 ? "bg-zinc-50 dark:bg-zinc-800/30" : "";
    const rec = recommendation(f);
    const others = f.candidates.map((c, i) => ({ c, i })).filter(({ c }) => c !== rec || s.value !== rec.value);
    const onlyLow = !rec && f.candidates.length > 0 && !f.existing && f.candidates.every((c) => c.confidence === "low");
    const lowNote = f.candidates.find((c) => c.note)?.note;
    const typedCand = f.candidates.find((c) => c.value === s.value.trim());
    return (
      <Fragment key={key}>
        <tr className={`${stripe} [&>td]:align-top`} data-testid="intl-row" data-tag={f.tag} data-current={f.current}>
          <td className="py-1.5 pl-1 pr-2">
            <div className="flex h-7.5">
              <input type="checkbox" checked={s.checked} aria-label={t("intlReview.selectRow", { name: f.current })} data-testid="intl-check" onChange={(e) => set(f, { checked: e.target.checked })} />
            </div>
          </td>
          <td className="whitespace-nowrap py-1.5 pr-2 text-xs text-zinc-600 dark:text-zinc-300">
            <span className="flex min-h-7.5 font-mono">{f.tag}</span>
            {label && <div className="tabular-nums">{label}</div>}
          </td>
          <td className="min-w-[7rem] py-1.5 pr-3 [overflow-wrap:anywhere]" data-testid="intl-current">
            <div className="flex min-h-7.5">{f.current}</div>
          </td>
          <td className="min-w-[9rem] space-y-1 py-1.5 pr-4 [overflow-wrap:anywhere]">
            {rec ? (
              <div className="[&_.badge]:max-w-full [&_.badge]:whitespace-normal" data-testid="intl-recommended">
                <div className="flex min-h-7.5 font-medium">{rec.value}</div>
                {rec.release?.startsWith("musicbrainz:") ? (
                  <a className="link" href={`https://musicbrainz.org/release/${encodeURIComponent(rec.release.slice(12))}`} target="_blank" rel="noreferrer">
                    <SourceChip c={rec} />
                  </a>
                ) : <SourceChip c={rec} />}
              </div>
            ) : (
              <span className="flex min-h-7.5 text-xs text-zinc-500 dark:text-zinc-400">{f.candidates.length === 0 ? t("intlReview.noCandidates") : t("intlReview.noneRecommended")}</span>
            )}
            {others.length > 0 && (
              <select
                className="select block !py-0.5 text-xs"
                value=""
                aria-label={t("intlReview.otherFor", { name: f.current })}
                data-testid="intl-others"
                onChange={(e) => {
                  const c = f.candidates[Number(e.target.value)];
                  if (c) set(f, { value: c.value, checked: true });
                }}
              >
                <option value="">{t("intlReview.others", { n: others.length })}</option>
                {others.map(({ c, i }) => (
                  <option key={i} value={i}>
                    {`${c.value} — ${chipText(c)}${c.confidence === "low" ? ` (${t("intlReview.low")})` : ""}`}
                  </option>
                ))}
              </select>
            )}
            {onlyLow && (
              <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="intl-low-note">
                {t("intlReview.lowNote")}
                {lowNote ? ` ${tMsg(lowNote)}` : ""}
              </p>
            )}
          </td>
          <td className="min-w-[10rem] space-y-0.5 py-1.5">
            <input className="input block !py-1" value={s.value} aria-label={t("intlReview.resultFor", { name: f.current })} data-testid="intl-result" onChange={(e) => typed(f, e.target.value)} />
            {f.existing && s.value.trim() === f.existing && <div className="text-xs text-zinc-500 dark:text-zinc-400">{t("intlReview.stored")}</div>}
            {typedCand !== rec && typedCand?.release?.startsWith("musicbrainz:") && (
              <a className="link text-xs" href={`https://musicbrainz.org/release/${encodeURIComponent(typedCand.release.slice(12))}`} target="_blank" rel="noreferrer">
                {chipText(typedCand)}
              </a>
            )}
            {typedCand?.confidence === "low" && <div className="text-xs text-amber-700 dark:text-amber-400">{t("intlReview.low")}</div>}
            {(open || s.value.trim() || f.existing) && (
              <button
                type="button"
                className="inline-flex items-center gap-0.5 text-xs text-blue-700 dark:text-blue-300"
                aria-label={t("intlReview.exportPreviewFor", { name: f.current })}
                aria-expanded={open}
                aria-controls={previewId}
                data-testid="intl-export-toggle"
                onClick={() => setOpenPreviews((prev) => ({ ...prev, [key]: !prev[key] }))}
              >
                <ChevronRight className={open ? "rotate-90" : ""} size={12} aria-hidden />
                {t("intlReview.exportPreview")}
              </button>
            )}
          </td>
        </tr>
        {open && (
          <tr className={stripe}>
            <td colSpan={3} />
            <td colSpan={2} className="pb-2">
              <IntlExportedTags id={previewId} albumId={albumId} body={{ tag: f.tag, track_ids: f.track_ids, edits }} trackLabel={trackLabel} />
            </td>
          </tr>
        )}
      </Fragment>
    );
  };

  // both tables (album, tracks) share one fixed layout, so their columns line up
  const head = (
    <>
    <colgroup>
      <col className="w-7" />
      <col className="w-24" />
      <col className="w-[24%]" />
      <col />
      <col className="w-[34%]" />
    </colgroup>
    <thead className="text-left text-xs text-zinc-500 dark:text-zinc-400">
      <tr>
        <th className="w-6" />
        <th className="pr-2 font-medium">{t("intlReview.colField")}</th>
        <th className="pr-2 font-medium">{t("intlReview.colCurrent")}</th>
        <th className="pr-2 font-medium">{t("intlReview.colSuggested")}</th>
        <th className="font-medium">{t("intlReview.colInternational")}</th>
      </tr>
    </thead>
    </>
  );

  const trackTable = (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] table-fixed text-sm" data-testid="intl-track-rows">
        {head}
        <tbody>
          {titleFields.map((f, index) => (
            fieldRow(f, trackNumber(trackById.get(f.track_ids[0] as number), multiDisc), index)
          ))}
        </tbody>
      </table>
    </div>
  );

  return (
    <div className="flex min-h-full flex-col" data-testid="intl-review">
      <div className="flex-1 space-y-4">
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("intlReview.help")}</p>

        {q.isLoading && (
          <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status" data-testid="intl-loading">
            <Spinner /> {t("intlReview.loading")}
          </p>
        )}
        {q.error && <Alert tone="error">{q.error.message}</Alert>}

        {data && (
          <>
            <section className="space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("intlReview.matchedRelease")}</h3>
              <ReleaseSummary chosen={chosen} trackCount={trackCount} />
              {data.release_candidates.length > 1 && (
                <select
                  className="select text-xs"
                  value={data.chosen ?? ""}
                  aria-label={t("intlReview.otherReleases")}
                  data-testid="intl-release-select"
                  disabled={busy}
                  onChange={(e) => setRelease(e.target.value)}
                >
                  {data.release_candidates.map((r) => (
                    <option key={r.id} value={r.id}>
                      {releaseLabel(r, true)}
                    </option>
                  ))}
                </select>
              )}
              <form className="flex gap-2" onSubmit={submitSearch}>
                <input className="input min-w-0 flex-1 !py-1" value={qText} placeholder={t("intlReview.searchPlaceholder")} aria-label={t("intlReview.searchLabel")} data-testid="intl-query" onChange={(e) => setQText(e.target.value)} />
                <Button type="submit" size="sm" icon={Search} disabled={busy} data-testid="intl-search">
                  {t("intlReview.searchAgain")}
                </Button>
              </form>
              {data.errors.length > 0 && (
                <ul className="text-xs text-amber-700 dark:text-amber-400" data-testid="intl-errors">
                  {data.errors.map((e) => (
                    <li key={e.source}>{t("intlReview.sourceError", { source: SOURCE_NAME[e.source as keyof typeof SOURCE_NAME] ?? e.source, error: tMsg(e.error) })}</li>
                  ))}
                </ul>
              )}
              {data.sources.discogs === "not_configured" && (
                <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="intl-discogs-hint">
                  {t("intlReview.discogsHint")}{" "}
                  <SettingsLink search={{ tab: "albums", section: "online" }}>
                    {t("intlReview.openSettings")}
                  </SettingsLink>
                </p>
              )}
            </section>

            {busy && (
              <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
                <Spinner /> {t("intlReview.loading")}
              </p>
            )}

            {noMatch && (
              <div className="space-y-2 rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="intl-no-match">
                <p>{t("intlReview.noMatch", { sources: sourcesAsked })}</p>
                <Button size="sm" disabled={keep.isPending} onClick={() => keep.mutate()} data-testid="intl-keep-original-banner">
                  {t("intlReview.keepOriginal")}
                </Button>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("intlReview.manualHint")}</p>
              </div>
            )}

            <div className={busy ? "opacity-60" : ""}>
              {hidden > 0 && <p className="mb-2 text-xs text-zinc-500 dark:text-zinc-400" data-testid="intl-hidden">{t("intlReview.hiddenLatin", { n: hidden })}</p>}
              {artistCredits.length > 0 && (
                <section className="mb-3 space-y-2">
                  <div className="flex flex-wrap gap-1" role="group" aria-label={t("intlReview.artistMode")}>
                    <Button size="sm" variant={individual ? "ghost" : "secondary"} aria-pressed={!individual} onClick={() => setArtistMode("whole")} data-testid="intl-whole-credits">
                      {t("intlReview.wholeCredits")}
                    </Button>
                    <Button size="sm" variant={individual ? "secondary" : "ghost"} aria-pressed={individual} onClick={() => setArtistMode("individual")} data-testid="intl-individual-artists">
                      {t("intlReview.individualArtists")}
                    </Button>
                  </div>
                  {individual && <IntlArtistCredits review={creditReview} draft={artistDraft} previewFor={previewFor} onChange={setArtistDraft} />}
                </section>
              )}
              {albumFields.length > 0 && (
                <section className="space-y-1">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("intlReview.albumRows")}</h3>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[44rem] table-fixed text-sm" data-testid="intl-album-rows">
                      {head}
                      <tbody>
                        {albumFields.map((f, index) => (
                          fieldRow(f, f.track_ids.length > 1 ? t("intlReview.onTracks", { n: f.track_ids.length }) : "", index)
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
              {titleFields.length > 0 && (
                <section className="mt-4 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("intlReview.trackRows")}</h3>
                    <span className="flex gap-1">
                      <Button size="sm" variant="ghost" onClick={acceptAll} data-testid="intl-accept-all">
                        {t("intlReview.acceptAll")}
                      </Button>
                      <Button size="sm" variant="ghost" onClick={clearAll} data-testid="intl-clear">
                        {t("intlReview.clearSelection")}
                      </Button>
                    </span>
                  </div>
                  {noLatinTracks && chosen && (
                    <p className="text-sm text-amber-700 dark:text-amber-400" data-testid="intl-no-latin-tracks">
                      {t("intlReview.noLatinTracks", { source: SOURCE_NAME[chosen.source] })}
                    </p>
                  )}
                  {noLatinTracks ? (
                    <details data-testid="intl-track-details">
                      <summary className="cursor-pointer text-xs text-zinc-600 dark:text-zinc-400">{t("intlReview.enterByHand", { n: titleFields.length })}</summary>
                      {trackTable}
                    </details>
                  ) : (
                    trackTable
                  )}
                </section>
              )}
            </div>
          </>
        )}
      </div>
      <div data-intl-review-footer className="sticky -bottom-4 -mx-5 -mb-4 mt-3 space-y-1 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        {exporting && <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="intl-export-running">{t("intlReview.exportRunning")}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          {!noMatch && (
            <Button disabled={keep.isPending || !data} onClick={() => keep.mutate()} data-testid="intl-keep-original" title={t("intlReview.keepOriginalHint")}>
              {t("intlReview.keepOriginal")}
            </Button>
          )}
          <Button onClick={onClose} disabled={apply.isPending} data-testid="review-close">
            {t("common.close")}
          </Button>
          <Button variant="primary" icon={Languages} disabled={editCount === 0 || apply.isPending || exporting} onClick={() => apply.mutate()} data-testid="intl-apply">
            {t("intlReview.apply", { n: editCount })}
          </Button>
        </div>
      </div>
    </div>
  );
}
