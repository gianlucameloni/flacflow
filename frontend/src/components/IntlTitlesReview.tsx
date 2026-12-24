import { useEditionMarkets } from "./EditionMarkets";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, Search } from "lucide-react";
import { type FormEvent, Fragment, useId, useMemo, useState } from "react";
import { api } from "../api/client";
import type { IntlField, TrackRow } from "../api/types";
import { hasCjk } from "../grid/intl";
import { lookup } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, useT } from "../i18n";
import { type ReviewBodyProps, useDraftPart } from "./reviewDraft";
import { artistCreditReview, emptyArtistCreditDraft, IntlArtistCredits } from "./IntlArtistCredits";
import { IntlExportedTags, IntlExportPreview } from "./IntlExportPreview";
import { SettingsLink } from "./SettingsLink";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { SOURCE_NAME, SourceChip, chipText, initial, listedFields, recommendation, ReleaseSummary, releaseLabel, rowKey, titleSources, toEdit, type RowState } from "./intlShared";
import { Spinner } from "./ui/Spinner";
import "./IntlTitlesReview.css";

function trackNumber(track: TrackRow | undefined, multiDisc: boolean): string {
  if (!track) return "";
  const number = parseInt(lookup(track.tags, "TRACKNUMBER")?.[0] ?? "", 10);
  const disc = parseInt(lookup(track.tags, "DISCNUMBER")?.[0] ?? "", 10) || track.suggested_disc || 1;
  if (Number.isNaN(number)) return "";
  const label = String(number).padStart(2, "0");
  return multiDisc ? `${disc}-${label}` : label;
}

const FIELD_LABELS = {
  ALBUM: "intlReview.fieldAlbum",
  ALBUMARTIST: "intlReview.fieldAlbumArtist",
  ARTIST: "intlReview.fieldArtist",
  TITLE: "intlReview.fieldTitle",
} as const;

const primarySuggestion = (field: IntlField) => recommendation(field) ?? field.candidates[0];

function hasEdit(field: IntlField, state: RowState): boolean {
  return state.value.trim() !== (field.existing ?? "");
}

export function IntlTitlesReview({ albumId, onClose, release, choose: setRelease, setParts, otherEdits, changed: releaseChanged }: ReviewBodyProps) {
  const t = useT();
  const qc = useQueryClient();
  const [previous, setPrevious] = useState(release);
  const [discFilter, setDiscFilter] = useState("");
  const [qText, setQText] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [showReleaseControls, setShowReleaseControls] = useState(false);
  const [rows, setRows] = useState<Record<string, RowState>>({});
  const [artistMode, setArtistMode] = useState<"whole" | "individual">();
  const [artistDraft, setArtistDraft] = useState(emptyArtistCreditDraft);
  const [includeArtistEdits, setIncludeArtistEdits] = useState(true);
  const [openPreviews, setOpenPreviews] = useState<Record<string, boolean>>({});
  const id = useId();
  if (previous !== release) {
    setPrevious(release);
    setRows((current) => Object.fromEntries(Object.entries(current).map(([key, row]) => [key, { ...row, checked: false, candidate: undefined }])));
    setIncludeArtistEdits(false);
  }

  const q = useQuery({
    queryKey: ["intl-titles", albumId, submittedQ, release],
    queryFn: () => api.intlTitles(albumId, submittedQ, release),
    retry: false,
    gcTime: 0,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    placeholderData: keepPreviousData,
  });
  const tracks = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId) });
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, refetchInterval: 1500 });
  const exporting = (runs.data ?? []).some((run) => run.status === "running");
  const data = q.data;
  const fields = useMemo(() => listedFields(data?.fields) ?? [], [data?.fields]);
  const artistCredits = useMemo(() => (data?.artist_credits ?? []).filter((c) => hasCjk(c.original) || c.international.some(Boolean) || Object.values(c.suggestions ?? {}).some(list => list.some(v => v.edition_style))), [data?.artist_credits]);
  const creditReview = artistCreditReview(artistCredits, artistDraft);
  const hasSplit = artistCredits.some((c) => c.separators.length > 0);
  const individual = (artistMode ?? (hasSplit ? "individual" : "whole")) === "individual";
  const visibleFields = fields.filter((f) => !individual || (f.tag !== "ARTIST" && f.tag !== "ALBUMARTIST"));
  const artistEdits = individual && includeArtistEdits ? creditReview.edits : [];
  const hidden = (data?.fields.length ?? 0) - fields.length;
  const trackById = useMemo(() => new Map((tracks.data?.tracks ?? []).map((track) => [track.id, track])), [tracks.data]);
  const trackCount = tracks.data?.tracks.length ?? 0;
  const multiDisc = useMemo(() => new Set((tracks.data?.tracks ?? []).map((track) => parseInt(lookup(track.tags, "DISCNUMBER")?.[0] ?? "", 10) || track.suggested_disc || 1)).size > 1, [tracks.data]);

  const stateOf = (field: IntlField): RowState => {
    const current = rows[rowKey(field)];
    if (current) return current;
    const fallback = initial(field);
    return releaseChanged && data?.review_revision ? { ...fallback, checked: false } : fallback;
  };
  const setRow = (field: IntlField, state: RowState) => !field.ambiguous && setRows((current) => ({ ...current, [rowKey(field)]: state }));
  const selected = visibleFields.filter((field) => !field.ambiguous && stateOf(field).checked && hasEdit(field, stateOf(field)));
  const edits = [...selected.map((field) => toEdit(field, stateOf(field).value, stateOf(field).candidate)), ...artistEdits];
  const trackLabel = (trackId: number) => {
    const track = trackById.get(trackId);
    if (!track) return `#${trackId}`;
    return [trackNumber(track, multiDisc), lookup(track.tags, "TITLE")?.[0] ?? track.filename].filter(Boolean).join(". ");
  };
  const previewFor = (tag: IntlField["tag"], track_ids: number[], name: string, hasAlternate: boolean) => (
    <IntlExportPreview albumId={albumId} name={name} body={{ tag, track_ids, edits }} trackLabel={trackLabel} hasAlternate={hasAlternate} />
  );

  const discOf = (field: IntlField) => {
    const track = trackById.get(field.track_ids[0]!);
    return String(track && (Number(lookup(track.tags, "DISCNUMBER")?.[0]) || track.suggested_disc || track.disc) || 1);
  };
  useDraftPart(setParts, "intl_titles", {
    hidden: discFilter ? selected.filter((field) => field.tag === "TITLE" && discOf(field) !== discFilter).length : 0,
    review_revision: data?.review_revision, saved_release: data?.saved_release, chosen: data?.chosen, unavailable_release: data?.unavailable_release,
    artistSuggestions: q.isPlaceholderData ? [] : data?.artist_credits?.filter((credit) => credit.suggestions),
    intl_edits: edits, edited: !!Object.keys(rows).length || !!creditReview.edits.length, busy: q.isFetching,
    replacements: selected.filter((field) => field.existing).length + artistEdits.length,
  });

  const apply = useMutation({
    mutationFn: () => api.intlApply(albumId, edits),
    onSuccess: (result) => {
      void qc.invalidateQueries({ predicate: (query) => query.queryKey[0] !== "intl-titles" });
      toastUndoable(qc, result, t("intlReview.applied", { n: result.tags_written }));
      onClose();
    },
    onError: (error: Error) => toast(error.message, "error"),
  });
  const keep = useMutation({
    mutationFn: () => api.dismissFinding(albumId, "intl_titles"),
    onSuccess: () => {
      void qc.invalidateQueries({ predicate: (query) => !["intl-titles", "cover-search", "online-fill"].includes(String(query.queryKey[0])) });
      toast(t("intlReview.kept"));
      onClose();
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    const query = qText.trim();
    if (query === submittedQ && (!release || release === "none") && !data?.saved_release) void q.refetch();
    else {
      const next = data?.saved_release || release || data?.review_revision ? "none" : "";
      if (next === release && data?.review_revision) {
        setRows((current) => Object.fromEntries(Object.entries(current).map(([key, row]) => [key, { ...row, checked: false, candidate: undefined }])));
        setIncludeArtistEdits(false);
        if (query === submittedQ) void q.refetch();
      }
      setRelease(next);
      setSubmittedQ(query);
    }
  };

  const recommendedFields = visibleFields.filter((field) => recommendation(field) && !field.existing);
  const acceptAll = () => setRows((current) => ({ ...current, ...Object.fromEntries(recommendedFields.map((field) => [rowKey(field), initial(field)])) }));
  const clearAll = () => {
    setRows((current) => ({ ...current, ...Object.fromEntries(fields.map((field) => [rowKey(field), { ...stateOf(field), checked: false }])) }));
    setIncludeArtistEdits(false);
  };

  const markets = useEditionMarkets(data?.release_candidates, data?.chosen, { resultsAt: q.dataUpdatedAt });
  const chosen = data?.release_candidates.find((candidate) => candidate.id === data.chosen);
  const noMatch = !!data && fields.every((field) => field.candidates.length === 0);
  const albumFields = visibleFields.filter((field) => field.tag !== "TITLE");
  const order = ["ALBUMARTIST", "ALBUM", "ARTIST"];
  albumFields.sort((a, b) => order.indexOf(a.tag) - order.indexOf(b.tag));
  const titleFields = visibleFields.filter((field) => field.tag === "TITLE");
  const suggestionSources = new Set(visibleFields.map(primarySuggestion).flatMap((suggestion) => suggestion ? [suggestion.source] : []));
  const suggestionSource = suggestionSources.size === 1 ? suggestionSources.values().next().value : undefined;
  const suggestionLabel = suggestionSource ? t("intlReview.sourceSuggestion", { source: SOURCE_NAME[suggestionSource] }) : t("intlReview.colSuggested");
  const busy = q.isFetching;
  const saving = apply.isPending || keep.isPending;
  const saveDisabled = busy || saving || exporting || !runs.isSuccess;
  const noLatinTracks = !!chosen && chosen.provides?.tracks === 0 && titleFields.length > 0 && titleFields.every((field) => field.candidates.length === 0);

  const fieldRow = (field: IntlField, label: string, index: number) => {
    const state = stateOf(field);
    const key = rowKey(field);
    const open = !!openPreviews[key];
    const previewId = `${id}-${field.tag === "TITLE" ? "track" : "album"}-${index}`;
    const changed = hasEdit(field, state);
    const selected = !field.ambiguous && changed && state.checked;
    const recommended = recommendation(field);
    const suggestion = primarySuggestion(field);
    const others = field.candidates.filter((candidate) => candidate !== suggestion);
    const typedCandidate = state.candidate ?? field.candidates.find((candidate) => candidate.value === state.value.trim());
    const review = typedCandidate && (typedCandidate.confidence === "low" || typedCandidate !== recommended);
    const status = !changed ? (field.existing ? "saved" : "empty")
      : !selected ? "excluded" : !state.value.trim() ? "remove"
      : review ? "review" : typedCandidate ? "selected" : "edited";
    const useSuggestion = suggestion && !(state.value.trim() === suggestion.value && (selected || !changed));
    const fromMatchedRelease = !!chosen && suggestion?.release === chosen.id;
    const showLowNote = suggestion?.confidence === "low" && (suggestion.note || chosen?.confidence !== "low" || !fromMatchedRelease);
    const showSource = suggestion && (suggestion.market || !(fromMatchedRelease && suggestionSource === chosen.source && !suggestion.romanized && (suggestion.kind === "official" || suggestion.kind === "translation")));
    const sourceUrl = suggestion?.release?.startsWith("musicbrainz:") ? `https://musicbrainz.org/release/${encodeURIComponent(suggestion.release.slice(12))}` : undefined;
    return (
      <Fragment key={key}>
        <div role="row" className="intl-name-grid intl-name-row" data-doubt={!recommended && !selected && !field.existing} data-selected={selected} data-testid="intl-row" data-tag={field.tag} data-current={field.current}>
          <div role="cell" className="intl-name-check">
            <input type="checkbox" checked={selected} disabled={!changed || saving || field.ambiguous} aria-label={t("intlReview.selectRow", { name: field.current })} data-testid="intl-check" onChange={(event) => setRow(field, { ...state, checked: event.target.checked })} />
          </div>
          <div role="rowheader" className="intl-name-field text-zinc-600 dark:text-zinc-300">
            {label || t(FIELD_LABELS[field.tag])}
            {field.tag !== "TITLE" && trackCount > field.track_ids.length && (
              <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("count.track", { n: field.track_ids.length })}</span>
            )}
          </div>
          <div role="cell" className="intl-name-original" data-testid="intl-current">{field.current}</div>
          <div role="cell" className="intl-name-suggestion">
            <span className="intl-name-mobile-label">{suggestionLabel}</span>
            {suggestion ? (
              <>
                <div className="intl-name-primary flex items-center justify-between gap-2" data-testid={recommended ? "intl-recommended" : "intl-suggestion"}>
                  {!showSource && sourceUrl ? (
                    <a className="link min-w-0" href={sourceUrl} target="_blank" rel="noreferrer" title={chipText(suggestion)}>{suggestion.value}</a>
                  ) : (
                    <span className="min-w-0" title={!showSource ? chipText(suggestion) : undefined}>
                      {suggestion.value}{!showSource && <span className="sr-only"> · {chipText(suggestion)}</span>}
                    </span>
                  )}
                  <button
                    type="button"
                    className="intl-name-action shrink-0"
                    disabled={!useSuggestion || saving || field.ambiguous}
                    aria-label={t(useSuggestion ? "intlReview.useSuggestionFor" : "intlReview.suggestionInWorkspace", { name: suggestion.value, original: field.current })}
                    data-testid="intl-use"
                    onClick={() => setRow(field, { value: suggestion.value, candidate: suggestion, checked: true })}
                  >
                    {useSuggestion ? t("intlReview.useSuggestion") : <Check size={14} aria-hidden />}
                  </button>
                </div>
                {(showSource || others.length > 0) && <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs [&_.badge]:whitespace-normal">
                  {showSource && (sourceUrl ? (
                    <a className="link" href={sourceUrl} target="_blank" rel="noreferrer"><SourceChip c={suggestion} /></a>
                  ) : <SourceChip c={suggestion} />)}
                  {others.length > 0 && (
                    <select
                      className="select w-auto max-w-full !px-1.5 !py-0.5 text-xs"
                      value=""
                      aria-label={t("intlReview.otherFor", { name: field.current })}
                      data-testid="intl-others"
                      disabled={saving || field.ambiguous}
                      onChange={(event) => {
                        const candidate = others[parseInt(event.target.value, 10)];
                        if (candidate) setRow(field, { value: candidate.value, candidate, checked: true });
                      }}
                    >
                      <option value="">{t("intlReview.others", { n: others.length })}</option>
                      {others.map((candidate, i) => (
                        <option key={i} value={i}>
                          {`${candidate.value} — ${chipText(candidate)}${candidate.confidence === "low" ? ` (${t("intlReview.low")})` : ""}`}
                        </option>
                      ))}
                    </select>
                  )}
                </div>}
                {showLowNote && (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-300" data-testid="intl-low-note">
                    {t("intlReview.lowNote")}{suggestion.note ? ` ${tMsg(suggestion.note)}` : ""}
                  </p>
                )}
              </>
            ) : <span className="intl-name-primary flex items-center text-xs text-zinc-500 dark:text-zinc-400">{t("intlReview.noCandidates")}</span>}
          </div>
          <div role="cell" className="intl-name-workspace">
            <label>
              <span className="intl-name-mobile-label">{t("intlReview.colInternational")}</span>
              <input className="input h-9 !py-1" value={state.value} disabled={saving || field.ambiguous} aria-label={t("intlReview.resultFor", { name: field.current })} data-testid="intl-result" onChange={(event) => {
                const value = event.target.value;
                setRow(field, { value, checked: value.trim() !== (field.existing ?? "") });
              }} />
            </label>
            {field.ambiguous && <span className="text-xs text-amber-700">{t("metadata.loss.ambiguous_credit")}</span>}
            {typedCandidate && (typedCandidate.track_date || typedCandidate.collection_date) && <span className="text-xs">{[typedCandidate.market, typedCandidate.track_ref, typedCandidate.track_date, typedCandidate.collection_date].filter(Boolean).join(" · ")}</span>}
            {typedCandidate !== suggestion && typedCandidate?.release?.startsWith("musicbrainz:") && (
              <a className="link text-xs" href={`https://musicbrainz.org/release/${encodeURIComponent(typedCandidate.release.slice(12))}`} target="_blank" rel="noreferrer">{chipText(typedCandidate)}</a>
            )}
          </div>
          <div role="cell" data-testid="intl-status" className={`intl-name-status text-xs ${status === "review" || status === "remove" ? "text-amber-700 dark:text-amber-300" : selected ? "text-blue-700 dark:text-blue-300" : "text-zinc-600 dark:text-zinc-400"}`}>
            {t(`intlReview.status.${status}`)}
          </div>
          <div role="cell" className="intl-name-export">
            <button
              type="button"
              className="intl-name-action inline-flex items-center gap-0.5"
              aria-label={t("intlReview.exportPreviewFor", { name: field.current })}
              aria-expanded={open}
              aria-controls={previewId}
              data-testid="intl-export-toggle"
              onClick={() => setOpenPreviews((current) => ({ ...current, [key]: !open }))}
            >
              {t("intlReview.previewAction")} <ChevronDown size={12} className={open ? "rotate-180" : ""} aria-hidden />
            </button>
          </div>
        </div>
        {open && (
          <div role="row" className="intl-name-preview">
            <div role="cell" aria-colspan={7}>
              <IntlExportedTags id={previewId} albumId={albumId} body={{ tag: field.tag, track_ids: field.track_ids, edits }} trackLabel={trackLabel} draft={selected} />
            </div>
          </div>
        )}
      </Fragment>
    );
  };

  const discs = [...new Set(titleFields.map(discOf))];
  const shown = titleFields.filter((field) => !discFilter || discOf(field) === discFilter);
  const trackRows = shown.map((field, index) => fieldRow(field, trackNumber(trackById.get(field.track_ids[0]!), multiDisc), index));
  const action = (
    <Button
      className="shrink-0"
      data-testid="intl-change-release"
      aria-expanded={showReleaseControls}
      aria-controls={`${id}-release-controls`}
      onClick={() => setShowReleaseControls((open) => !open)}
    >
      {t("intlReview.changeRelease")} <ChevronDown size={13} className={showReleaseControls ? "rotate-180" : ""} aria-hidden />
    </Button>
  );

  return (
    <>
      <div className="flex flex-wrap gap-2 text-sm">
        <p>{t("intlReview.help")}</p>
        {hidden > 0 && <span data-testid="intl-hidden">{t("intlReview.hiddenLatin", { n: hidden })}</span>}
        {exporting && <p role="status" data-testid="intl-export-running">{t("intlReview.exportRunning")}</p>}
      </div>
      <div className="space-y-4" data-testid="intl-review">
        {(data || q.error) && (
          <section aria-label={t("intlReview.matchedRelease")} className="intl-release-card" data-review={chosen?.confidence === "low"}>
            <div className="intl-release-line">
              <ReleaseSummary chosen={chosen} trackCount={trackCount} compact />
              {action}
            </div>
            <div id={`${id}-release-controls`} hidden={!showReleaseControls} className="mt-3 space-y-2 border-t border-zinc-300 pt-3 dark:border-zinc-700">
              {markets.controls}
              {!!data?.release_candidates.length && (
                <select
                  className="select w-full text-sm"
                  value={data.chosen ?? ""}
                  aria-label={t("intlReview.otherReleases")}
                  data-testid="intl-release-select"
                  disabled={saving}
                  onChange={(event) => setRelease(event.target.value)}
                >
                  {markets.list.map((candidate) => <option key={candidate.id} value={candidate.id}>{releaseLabel(candidate, true)}</option>)}
                </select>
              )}
              <form className="flex flex-wrap gap-2" onSubmit={submitSearch}>
                <input className="input min-w-0 flex-1 !py-1" value={qText} placeholder={t("intlReview.searchPlaceholder")} aria-label={t("intlReview.searchLabel")} data-testid="intl-query" onChange={(event) => setQText(event.target.value)} />
                <Button type="submit" size="sm" icon={Search} disabled={busy || saving} data-testid="intl-search">{t("intlReview.searchAgain")}</Button>
              </form>
              {data?.sources.discogs === "not_configured" && (
                <p className="text-xs text-zinc-600 dark:text-zinc-400" data-testid="intl-discogs-hint">
                  {t("intlReview.discogsHint")}{" "}<SettingsLink search={{ tab: "albums", section: "online" }}>{t("intlReview.openSettings")}</SettingsLink>
                </p>
              )}
            </div>
            {!!data?.errors.length && (
              <ul className="mt-2 text-xs text-amber-700 dark:text-amber-300" data-testid="intl-errors">
                {data.errors.map((error) => <li key={error.source}>{t("intlReview.sourceError", { source: SOURCE_NAME[error.source as keyof typeof SOURCE_NAME] ?? error.source, error: tMsg(error.error) })}</li>)}
              </ul>
            )}
          </section>
        )}
        {busy && (
          <p className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400" role="status" data-testid="intl-loading"><Spinner /> {t("intlReview.loading")}</p>
        )}
        {q.error && <Alert tone="error">{q.error.message}</Alert>}
        {noMatch && (
          <div className="space-y-1 rounded-md border border-zinc-200 p-3 text-sm dark:border-zinc-700" data-testid="intl-no-match">
            <p>{t("intlReview.noMatch", { sources: titleSources(data?.sources) })}</p>
            <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("intlReview.manualHint")}</p>
          </div>
        )}
        {data && (
          <section aria-labelledby={`${id}-names`}>
            <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
              <h3 id={`${id}-names`} className="grow font-semibold">{t("intlReview.reviewNames")}</h3>
              <span className="text-zinc-600 dark:text-zinc-400">{t("intlReview.previewHelp")}</span>
              {recommendedFields.length > 0 && (
                <button type="button" className="intl-name-action" disabled={saving || recommendedFields.every((field) => stateOf(field).checked && stateOf(field).value === initial(field).value)} onClick={acceptAll} data-testid="intl-accept-all">{t("intlReview.acceptAll")}</button>
              )}
              {multiDisc && <select className="select w-auto" data-testid="intl-disc" aria-label={t("metadata.trackCount")} value={discFilter} onChange={(event) => setDiscFilter(event.target.value)}>
                <option value="">{t("metadata.all")}</option>
                {discs.map((disc) => <option key={disc} value={disc}>{t("metadata.disc", { n: disc })}</option>)}
              </select>}
              {discFilter && <Button size="sm" onClick={() => setRows((current) => ({ ...current, ...Object.fromEntries(shown.filter((f) => recommendation(f) && !f.existing).map((f) => [rowKey(f), initial(f)])) }))}>{t("intlReview.acceptAll")} · {t("metadata.disc", { n: discFilter })}</Button>}
              <Button size="sm" onClick={(event) => {
                const doubts = event.currentTarget.closest("section")?.querySelectorAll<HTMLElement>('[data-doubt="true"] input[type="text"], [data-doubt="true"] [data-testid="intl-result"]');
                if (!doubts?.length) return;
                const next = Array.from(doubts).find((element) => element.getBoundingClientRect().top > window.innerHeight * 0.6) ?? doubts[0];
                next?.scrollIntoView({ block: "center" });
                next?.focus({ preventScroll: true });
              }}>{t("metadata.next")}</Button>
              <button type="button" className="intl-name-action" disabled={saving || edits.length === 0} onClick={clearAll} data-testid="intl-clear">{t("intlReview.clearSelection")}</button>
            </div>
            {artistCredits.length > 0 && (
              <section className="mb-3 space-y-2">
                <div className="flex flex-wrap items-center gap-1" role="group" aria-label={t("intlReview.artistMode")}>
                  <Button size="sm" variant={individual ? "ghost" : "secondary"} aria-pressed={!individual} disabled={saving} onClick={() => setArtistMode("whole")} data-testid="intl-whole-credits">{t("intlReview.wholeCredits")}</Button>
                  <Button size="sm" variant={individual ? "secondary" : "ghost"} aria-pressed={individual} disabled={saving} onClick={() => setArtistMode("individual")} data-testid="intl-individual-artists">{t("intlReview.individualArtists")}</Button>
                  {individual && creditReview.edits.length > 0 && (
                    <label className="ml-2 flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={includeArtistEdits} disabled={saving} onChange={(event) => setIncludeArtistEdits(event.target.checked)} />{t("intlReview.includeArtistEdits")}
                    </label>
                  )}
                </div>
                {individual && <IntlArtistCredits review={creditReview} draft={artistDraft} previewFor={previewFor} disabled={saving} onChange={(draft) => { setArtistDraft(draft); setIncludeArtistEdits(true); }} />}
              </section>
            )}
            {(albumFields.length > 0 || titleFields.length > 0) && (
              <div role="table" aria-labelledby={`${id}-names`}>
                <div role="rowgroup" className="intl-name-head">
                  <div role="row" className="intl-name-grid">
                    <span role="columnheader" aria-label={t("intlReview.colSelection")} />
                    <span role="columnheader">{t("intlReview.colField")}</span>
                    <span role="columnheader">{t("intlReview.colCurrent")}</span>
                    <span role="columnheader">{suggestionLabel}</span>
                    <span role="columnheader">{t("intlReview.colInternational")}</span>
                    <span role="columnheader">{t("intlReview.colStatus")}</span>
                    <span role="columnheader">{t("intlReview.colExport")}</span>
                  </div>
                </div>
                {albumFields.length > 0 && (
                  <div role="rowgroup" data-testid="intl-album-rows">
                    <div role="row" className="intl-name-group">
                      <div role="cell" aria-colspan={7}>{t("intlReview.albumRows")}{trackCount > 0 && <span>{t("intlReview.onTracks", { n: trackCount })}</span>}</div>
                    </div>
                    {albumFields.map((field, index) => fieldRow(field, "", index))}
                  </div>
                )}
                {titleFields.length > 0 && (
                  <div role="rowgroup" data-testid="intl-track-rows">
                    <div role="row" className="intl-name-group">
                      <div role="cell" aria-colspan={7}>{t("intlReview.trackRows")}<span>{t("intlReview.titleCount", { n: titleFields.length })}</span></div>
                    </div>
                    {noLatinTracks && chosen ? (
                      <div role="row">
                        <div role="cell" aria-colspan={7}>
                          <p className="p-2 text-sm text-amber-700 dark:text-amber-300" data-testid="intl-no-latin-tracks">{t("intlReview.noLatinTracks", { source: SOURCE_NAME[chosen.source] })}</p>
                          <details data-testid="intl-track-details">
                            <summary className="cursor-pointer px-2 pb-2 text-sm text-zinc-600 dark:text-zinc-400">{t("intlReview.enterByHand", { n: titleFields.length })}</summary>
                            <div role="table" aria-label={t("intlReview.trackRows")}>
                              <div role="rowgroup">{trackRows}</div>
                            </div>
                          </details>
                        </div>
                      </div>
                    ) : trackRows}
                  </div>
                )}
              </div>
            )}
          </section>
        )}
      </div>
      <div className="flex flex-wrap justify-end gap-2">
        <Button disabled={saveDisabled || !data || otherEdits || !!(data?.review_revision && (creditReview.edits.length || Object.keys(rows).length))} onClick={() => keep.mutate()} data-testid="intl-keep-original" title={t("intlReview.keepOriginalHint")}>{t("intlReview.keepOriginal")}</Button>
        {!data?.review_revision && <Button variant="primary" disabled={saveDisabled || edits.length === 0} onClick={() => apply.mutate()} data-testid="intl-apply">{t("intlReview.apply", { n: edits.length })}</Button>}
      </div>
    </>
  );
}
