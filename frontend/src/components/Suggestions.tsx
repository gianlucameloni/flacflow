import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageUp, Languages, PanelRightOpen, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, IntlRelease } from "../api/types";
import { composeIntl } from "../grid/intl";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { toast } from "./Toast";
import { useKeepAsIs, useReview } from "./FindingAction";
import { SOURCE_NAME, ReleaseSummary, listedFields, recommendedRows } from "./intlShared";
import type { StatusItem } from "./statusModel";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

/** The review kind of a suggestion (statusModel: a note whose action opens a review panel). */
export const reviewKindOf = (it: StatusItem): string => (it.action?.type === "review" ? it.action.review_kind : "");

export const SUGGESTION_ICON = { intl_titles: Languages, cover: ImageUp } as const;
const iconOf = (kind: string) => SUGGESTION_ICON[kind as keyof typeof SUGGESTION_ICON] ?? PanelRightOpen;

const SOURCES = ["itunes", "discogs", "musicbrainz"] as const;

/**
 * The inline lookup of the international titles (DESIGN 18.10): nothing is asked until «Look up» is pressed, then the
 * matched release, a source menu, what would be stored and the three ways out, without opening the review panel.
 * «Apply recommended» stores exactly the rows the review panel preselects (intlShared.recommendedRows).
 */
function IntlLookup({ album }: { album: AlbumSummary }) {
  const t = useT();
  const qc = useQueryClient();
  const review = useReview(album.id);
  const keep = useMutation({
    mutationFn: () => api.dismissFinding(album.id, "intl_titles"),
    onSuccess: () => {
      void qc.invalidateQueries();
      toast(t("intlReview.kept"));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  const [asked, setAsked] = useState(false);
  const [release, setRelease] = useState("");

  const q = useQuery({
    queryKey: ["intl-titles", album.id, "", release],
    queryFn: () => api.intlTitles(album.id, "", release),
    enabled: asked,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    placeholderData: (prev) => prev, // changing the source keeps the summary on screen while it loads
  });
  const tracks = useQuery({ queryKey: ["album-tracks", album.id], queryFn: () => api.albumTracks(album.id), enabled: asked });
  const general = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings, enabled: asked });
  const runs = useQuery({ queryKey: ["export-runs-busy"], queryFn: api.exportRuns, gcTime: 0, enabled: asked });
  const exporting = (runs.data ?? []).some((r) => r.status === "running");
  const data = q.data;
  const format = general.data?.intl_format ?? "{original} ({international})";
  const rows = useMemo(() => recommendedRows(data?.fields), [data]);
  const translit = rows.filter((r) => r.candidate.kind === "transliteration").length;
  const preview = rows.find((r) => r.field.tag === "ALBUM") ?? rows.find((r) => r.field.tag !== "TITLE");
  const chosen: IntlRelease | undefined = data?.release_candidates.find((r) => r.id === data.chosen);
  const noMatch = !!data && (listedFields(data.fields) ?? []).every((f) => f.candidates.length === 0);
  const sourcesAsked = ["iTunes", "MusicBrainz", ...(data?.sources.discogs === "ok" ? ["Discogs"] : [])].join(", ");
  const busy = q.isFetching;

  const apply = useMutation({
    mutationFn: () => api.intlApply(album.id, rows.map((r) => r.edit)),
    onSuccess: (r) => {
      void qc.invalidateQueries({ predicate: (x) => x.queryKey[0] !== "intl-titles" });
      void q.refetch();
      toastUndoable(qc, t("intlReview.applied", { n: r.tags_written }));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  const keepOriginal = (
    <Button size="sm" disabled={keep.isPending} data-testid="suggestion-keep-original" title={t("intlReview.keepOriginalHint")} onClick={() => keep.mutate()}>
      {t("intlReview.keepOriginal")}
    </Button>
  );

  if (!asked)
    return (
      <Button size="sm" icon={Search} title={t("suggestions.lookupHint")} data-testid="suggestion-lookup" onClick={() => setAsked(true)}>
        {t("suggestions.lookup")}
      </Button>
    );

  return (
    <div className="w-full space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700" data-testid="suggestion-intl">
      {q.isLoading && (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status" data-testid="suggestion-loading">
          <Spinner /> {t("intlReview.loading")}
        </p>
      )}
      {q.error && (
        <div className="space-y-2" data-testid="suggestion-error">
          <p className="text-sm text-red-700 dark:text-red-400">{q.error.message}</p>
          {keepOriginal}
        </div>
      )}
      {data && noMatch && (
        <div className="space-y-2" data-testid="suggestion-no-match">
          <p className="text-sm">{t("intlReview.noMatch", { sources: sourcesAsked })}</p>
          <div className="flex flex-wrap gap-2">
            {/* nothing found: the panel still lets you type the international titles by hand */}
            <Button size="sm" icon={PanelRightOpen} data-testid="suggestion-review-manual" onClick={() => review("intl_titles", undefined)}>
              {t("suggestions.enterManually")}
            </Button>
            {keepOriginal}
          </div>
        </div>
      )}
      {data && !noMatch && (
        <div className={`space-y-2 ${busy ? "opacity-60" : ""}`}>
          <ReleaseSummary chosen={chosen} trackCount={tracks.data?.tracks.length ?? 0} />
          <label className="flex flex-wrap items-center gap-2 text-xs text-zinc-600 dark:text-zinc-300">
            {t("suggestions.source")}
            <select className="select min-w-0 text-xs" value={data.chosen ?? ""} disabled={busy} aria-label={t("suggestions.source")} data-testid="suggestion-source" onChange={(e) => setRelease(e.target.value)}>
              {SOURCES.map((src) => {
                const list = data.release_candidates.filter((r) => r.source === src);
                if (src === "discogs" && data.sources.discogs === "not_configured")
                  return (
                    <optgroup key={src} label={SOURCE_NAME[src]}>
                      <option disabled value="">
                        {t("suggestions.notConfigured")}
                      </option>
                    </optgroup>
                  );
                if (list.length === 0) return null;
                return (
                  <optgroup key={src} label={SOURCE_NAME[src]}>
                    {list.map((r) => (
                      <option key={r.id} value={r.id}>
                        {`${r.title} — ${r.artist}${r.date ? ` (${r.date.slice(0, 4)})` : ""}${r.tracks !== null ? ` · ${t("count.track", { n: r.tracks })}` : ""}${r.confidence === "low" ? ` · ${t("intlReview.low")}` : ""}`}
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </select>
          </label>
          <p className="text-sm" data-testid="suggestion-summary">
            {t("suggestions.recommended", { n: rows.length })}
            {translit > 0 && ` ${t("suggestions.ofWhichTranslit", { n: translit })}`}
          </p>
          {preview && (
            <p className="truncate text-xs text-zinc-600 dark:text-zinc-300" data-testid="suggestion-preview">
              {preview.field.current} → {composeIntl(format, preview.field.current, preview.edit.value)}
            </p>
          )}
          {exporting && <p className="text-xs text-amber-700 dark:text-amber-400">{t("intlReview.exportRunning")}</p>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" icon={Languages} disabled={rows.length === 0 || apply.isPending || exporting || busy} data-testid="suggestion-apply" onClick={() => apply.mutate()}>
              {t("suggestions.applyRecommended", { n: rows.length })}
            </Button>
            <Button size="sm" icon={PanelRightOpen} data-testid="suggestion-review-open" onClick={() => review("intl_titles", data.chosen ?? undefined)}>
              {t("suggestions.review")}
            </Button>
            {keepOriginal}
          </div>
        </div>
      )}
    </div>
  );
}

/** «Suggestions»: notes that carry a review action, in the line style of the action items, never counted. */
export function SuggestionsList({ album, items }: { album: AlbumSummary; items: StatusItem[] }) {
  const t = useT();
  const review = useReview(album.id);
  const keep = useKeepAsIs(album);
  return (
    <div className="space-y-1.5" data-testid="status-suggestions">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("status.suggestions")}</h3>
      <ul className="space-y-1.5">
        {items.map((it) => {
          const kind = reviewKindOf(it);
          const Icon = iconOf(kind);
          return (
            <li key={it.key} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" data-testid="suggestion-item" data-key={it.key} data-kind={kind}>
              <Icon size={14} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />
              <span className="min-w-0">{it.text}</span>
              {kind === "intl_titles" ? (
                <IntlLookup album={album} />
              ) : (
                <Button size="sm" icon={PanelRightOpen} data-testid="suggestion-review" onClick={() => review(kind)}>
                  {t("suggestions.review")}
                </Button>
              )}
              {it.dismissible && (
                <Button size="sm" variant="ghost" disabled={keep.isPending} title={t("findings.keepAsIsHint")} data-testid="finding-keep" onClick={() => keep.mutate({ key: it.key })}>
                  {t("findings.keepAsIs")}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Icon-only badge next to the status pill of a list row: one per open suggestion, opens the album page with its review. */
export function SuggestionBadges({ album, items }: { album: AlbumSummary; items: StatusItem[] }) {
  const t = useT();
  const review = useReview(album.id);
  return (
    <>
      {items.map((it) => {
        const kind = reviewKindOf(it);
        const tip = kind === "intl_titles" ? t("suggestions.badge.intl_titles") : kind === "cover" ? t("suggestions.badge.cover") : t("suggestions.badge.other");
        return <Button key={it.key} iconOnly size="sm" variant="ghost" icon={iconOf(kind)} label={tip} data-testid="suggestion-badge" data-kind={kind} onClick={() => review(kind)} />;
      })}
    </>
  );
}
