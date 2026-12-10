import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Check, Languages, Search, X } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { IntlCandidate, IntlEdit, IntlField, IntlRelease, TrackRow } from "../api/types";
import { composeIntl, hasCjk } from "../grid/intl";
import { lookup } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, translate, useT } from "../i18n";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

const SOURCE_NAME = { itunes: "iTunes", discogs: "Discogs", musicbrainz: "MusicBrainz" } as const;

/** «iTunes · official title»: the source and the kind of a candidate are always visible. */
const CHIPS = {
  itunes_official: "intlReview.chip.itunes_official",
  discogs_translation: "intlReview.chip.discogs_translation",
  musicbrainz_alias: "intlReview.chip.musicbrainz_alias",
  musicbrainz_transliteration: "intlReview.chip.musicbrainz_transliteration",
} as const;

function chipText(c: IntlCandidate): string {
  const key = CHIPS[`${c.source}_${c.kind}` as keyof typeof CHIPS];
  return key ? translate(key) : translate("intlReview.chip.other", { source: SOURCE_NAME[c.source] ?? c.source, kind: c.kind });
}

function SourceChip({ c }: { c: IntlCandidate }) {
  // a transliteration is a weaker kind of answer: dashed, neutral chip instead of the blue one
  return c.kind === "transliteration" ? (
    <Badge className="border border-dashed border-zinc-400 italic" data-testid="intl-chip" data-kind={c.kind} data-source={c.source}>
      {chipText(c)}
    </Badge>
  ) : (
    <Badge tone="info" data-testid="intl-chip" data-kind={c.kind} data-source={c.source}>
      {chipText(c)}
    </Badge>
  );
}

interface RowState {
  checked: boolean;
  value: string;
}

const rowKey = (f: IntlField) => `${f.tag}|${f.current}|${f.track_ids.join(",")}`;

/** What a row starts as: the existing international value (unchecked), else the recommendation (checked), else nothing. */
function initial(f: IntlField): RowState {
  if (f.existing) return { checked: false, value: f.existing };
  const rec = f.recommended !== null ? f.candidates[f.recommended] : undefined;
  return rec ? { checked: true, value: rec.value } : { checked: false, value: "" };
}

function trackNumber(t: TrackRow | undefined, multiDisc: boolean): string {
  if (!t) return "";
  const n = parseInt(lookup(t.tags, "TRACKNUMBER")?.[0] ?? "", 10);
  const d = parseInt(lookup(t.tags, "DISCNUMBER")?.[0] ?? "", 10) || t.suggested_disc || 1;
  if (Number.isNaN(n)) return "";
  return multiDisc ? `${d}-${n}` : String(n);
}

/**
 * Body of the `intl_titles` review (DESIGN 18.10): look the English / Latin names of the artist, album and titles up
 * (iTunes, MusicBrainz, Discogs with a token) and choose which ones to store as the `*_INTL` tags, as one undoable change.
 * Nothing is written until «Apply selected». The panel stays open afterwards and shows the stored values.
 */
export function IntlTitlesReview({ albumId, onClose }: { albumId: number; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [release, setRelease] = useState("");
  const [qText, setQText] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [rows, setRows] = useState<Record<string, RowState>>({});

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
  const general = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const runs = useQuery({ queryKey: ["export-runs-busy"], queryFn: api.exportRuns, gcTime: 0 });
  const exporting = (runs.data ?? []).some((r) => r.status === "running");
  const data = q.data;
  // a value already in Latin script has nothing to translate: not listed (unless it has a stored international value)
  const allFields = data?.fields;
  const fields = useMemo(() => allFields?.filter((f) => hasCjk(f.current) || !!f.existing), [allFields]);
  const hidden = (allFields?.length ?? 0) - (fields?.length ?? 0);
  const format = general.data?.intl_format ?? "{original} ({international})";
  const trackById = useMemo(() => new Map((tracks.data?.tracks ?? []).map((x) => [x.id, x] as const)), [tracks.data]);
  const trackCount = tracks.data?.tracks.length ?? 0;
  const multiDisc = useMemo(() => new Set((tracks.data?.tracks ?? []).map((x) => parseInt(lookup(x.tags, "DISCNUMBER")?.[0] ?? "", 10) || x.suggested_disc || 1)).size > 1, [tracks.data]);

  // a new lookup (or the same one after Apply) starts the rows again from what the data says
  useEffect(() => {
    if (fields) setRows(Object.fromEntries(fields.map((f) => [rowKey(f), initial(f)])));
  }, [fields]);

  const set = (f: IntlField, patch: Partial<RowState>) => setRows((r) => ({ ...r, [rowKey(f)]: { ...(r[rowKey(f)] ?? initial(f)), ...patch } }));
  const stateOf = (f: IntlField): RowState => rows[rowKey(f)] ?? initial(f);
  const typed = (f: IntlField, value: string) => set(f, { value, checked: value.trim() !== "" ? true : !!f.existing });

  /** Is the row part of the Apply: checked, and with a value to store or an existing one to remove */
  const selected = (fields ?? []).filter((f) => {
    const s = stateOf(f);
    return s.checked && (s.value.trim() !== "" || !!f.existing) && s.value.trim() !== (f.existing ?? "");
  });

  const apply = useMutation({
    mutationFn: () => {
      const edits: IntlEdit[] = selected.map((f) => {
        const value = stateOf(f).value.trim();
        const cand = f.candidates.find((c) => c.value === value);
        const e: IntlEdit = { tag: f.tag, track_ids: f.track_ids, value };
        if (f.tag === "ARTIST" || f.tag === "ALBUMARTIST") e.original = f.current;
        if (cand) e.source = cand.source;
        return e;
      });
      return api.intlApply(albumId, edits);
    },
    onSuccess: (r) => {
      void qc.invalidateQueries({ predicate: (x) => x.queryKey[0] !== "intl-titles" });
      void q.refetch();
      toastUndoable(qc, t("intlReview.applied", { n: r.tags_written }));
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

  const acceptAll = () => setRows(Object.fromEntries((fields ?? []).map((f) => [rowKey(f), f.recommended !== null && !f.existing ? initial(f) : (rows[rowKey(f)] ?? initial(f))])));
  const clearAll = () => setRows((r) => Object.fromEntries(Object.entries(r).map(([k, s]) => [k, { ...s, checked: false }])));

  const chosen: IntlRelease | undefined = data?.release_candidates.find((r) => r.id === data.chosen);
  const noMatch = !!data && (fields ?? []).every((f) => f.candidates.length === 0);
  const sourcesAsked = ["iTunes", "MusicBrainz", ...(data?.sources.discogs === "ok" ? ["Discogs"] : [])].join(", ");
  const albumFields = (fields ?? []).filter((f) => f.tag !== "TITLE");
  const order = ["ALBUMARTIST", "ALBUM", "ARTIST"];
  albumFields.sort((a, b) => order.indexOf(a.tag) - order.indexOf(b.tag));
  const titleFields = (fields ?? []).filter((f) => f.tag === "TITLE");
  const busy = q.isFetching;

  const releaseHeader = () => {
    if (!chosen) return <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("intlReview.noRelease")}</p>;
    const tracksOk = chosen.tracks !== null && chosen.tracks === trackCount;
    const dateOk = chosen.confidence === "full" || !tracksOk;
    const mark = (ok: boolean, label: string) => (
      <span className={ok ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"} data-ok={ok ? "1" : "0"}>
        {ok ? <Check size={12} className="inline" aria-hidden /> : <X size={12} className="inline" aria-hidden />} {label}
      </span>
    );
    return (
      <div className="space-y-1" data-testid="intl-release">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="info">{SOURCE_NAME[chosen.source]}</Badge>
          <span className="font-medium">{chosen.title}</span>
        </div>
        <div className="text-xs text-zinc-600 dark:text-zinc-300">
          {[chosen.artist, chosen.date.slice(0, 4), chosen.tracks !== null ? t("count.track", { n: chosen.tracks }) : ""].filter(Boolean).join(" · ")}
        </div>
        <div className="flex gap-3 text-xs" data-testid="intl-confidence">
          {mark(dateOk, t("intlReview.dateMatches"))}
          {mark(tracksOk, t("intlReview.tracksMatch"))}
        </div>
      </div>
    );
  };

  const fieldRow = (f: IntlField, label: string) => {
    const s = stateOf(f);
    const rec = f.recommended !== null ? f.candidates[f.recommended] : undefined;
    const others = f.candidates.map((c, i) => ({ c, i })).filter(({ i }) => i !== f.recommended);
    const onlyLow = !rec && f.candidates.length > 0 && !f.existing;
    const lowNote = f.candidates.find((c) => c.note)?.note;
    const typedCand = f.candidates.find((c) => c.value === s.value.trim());
    return (
      <tr key={rowKey(f)} className="align-top odd:bg-zinc-50 dark:odd:bg-zinc-800/30" data-testid="intl-row" data-tag={f.tag} data-current={f.current}>
        <td className="py-1.5 pl-1 pr-2">
          <input type="checkbox" checked={s.checked} aria-label={t("intlReview.selectRow", { name: f.current })} data-testid="intl-check" onChange={(e) => set(f, { checked: e.target.checked })} />
        </td>
        <td className="whitespace-nowrap py-1.5 pr-2 text-xs text-zinc-600 dark:text-zinc-300">
          <span className="font-mono">{f.tag}</span>
          {label && <div className="tabular-nums">{label}</div>}
        </td>
        <td className="min-w-[7rem] py-1.5 pr-2" data-testid="intl-current">
          {f.current}
        </td>
        <td className="min-w-[9rem] space-y-1 py-1.5 pr-2">
          {rec ? (
            <div data-testid="intl-recommended">
              <div className="font-medium">{rec.value}</div>
              <SourceChip c={rec} />
            </div>
          ) : (
            <span className="text-xs text-zinc-500 dark:text-zinc-400">{f.candidates.length === 0 ? t("intlReview.noCandidates") : t("intlReview.noneRecommended")}</span>
          )}
          {others.length > 0 && (
            <select
              className="select !py-0.5 text-xs"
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
          <input className="input !py-1" value={s.value} aria-label={t("intlReview.resultFor", { name: f.current })} data-testid="intl-result" onChange={(e) => typed(f, e.target.value)} />
          {s.value.trim() !== "" && (
            <div className="truncate text-xs text-zinc-500 dark:text-zinc-400" data-testid="intl-preview" title={composeIntl(format, f.current, s.value)}>
              {composeIntl(format, f.current, s.value)}
            </div>
          )}
          {f.existing && s.value.trim() === f.existing && <div className="text-xs text-zinc-500 dark:text-zinc-400">{t("intlReview.stored")}</div>}
          {typedCand?.confidence === "low" && <div className="text-xs text-amber-700 dark:text-amber-400">{t("intlReview.low")}</div>}
        </td>
      </tr>
    );
  };

  const head = (
    <thead className="text-left text-xs text-zinc-500 dark:text-zinc-400">
      <tr>
        <th className="w-6" />
        <th className="pr-2 font-medium">{t("intlReview.colField")}</th>
        <th className="pr-2 font-medium">{t("intlReview.colCurrent")}</th>
        <th className="pr-2 font-medium">{t("intlReview.colSuggested")}</th>
        <th className="font-medium">{t("intlReview.colResult")}</th>
      </tr>
    </thead>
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
              {releaseHeader()}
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
                      {`${SOURCE_NAME[r.source]} · ${r.title} — ${r.artist}${r.date ? ` (${r.date.slice(0, 4)})` : ""}${r.tracks !== null ? ` · ${t("count.track", { n: r.tracks })}` : ""}${r.confidence === "low" ? ` · ${t("intlReview.low")}` : ""}`}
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
                  <Link to="/settings" search={{ tab: "general" }} className="link">
                    {t("intlReview.openSettings")}
                  </Link>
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
              {albumFields.length > 0 && (
                <section className="space-y-1">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("intlReview.albumRows")}</h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm" data-testid="intl-album-rows">
                      {head}
                      <tbody>
                        {albumFields.map((f) => (
                          fieldRow(f, f.track_ids.length > 1 ? t("intlReview.onTracks", { n: f.track_ids.length }) : "")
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
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm" data-testid="intl-track-rows">
                      {head}
                      <tbody>
                        {titleFields.map((f) => (
                          fieldRow(f, trackNumber(trackById.get(f.track_ids[0] as number), multiDisc))
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
            </div>
          </>
        )}
      </div>
      <div className="sticky bottom-0 -mx-4 mt-3 space-y-1 border-t border-zinc-200 bg-white px-4 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        {exporting && <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="intl-export-running">{t("intlReview.exportRunning")}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          {!noMatch && (
            <Button disabled={keep.isPending || !data} onClick={() => keep.mutate()} data-testid="intl-keep-original" title={t("intlReview.keepOriginalHint")}>
              {t("intlReview.keepOriginal")}
            </Button>
          )}
          <Button onClick={onClose} disabled={apply.isPending}>
            {t("common.close")}
          </Button>
          <Button variant="primary" icon={Languages} disabled={selected.length === 0 || apply.isPending || exporting} onClick={() => apply.mutate()} data-testid="intl-apply">
            {t("intlReview.apply", { n: selected.length })}
          </Button>
        </div>
      </div>
    </div>
  );
}
