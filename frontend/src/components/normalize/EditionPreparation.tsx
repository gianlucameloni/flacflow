import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { api } from "../../api/client";
import type { CreditEdit } from "../../api/artistCredits";
import type { AlbumContext, NameMode, RuleMode } from "../../api/normalization";
import type { AlbumTracks, OnlineFill } from "../../api/types";
import { hasNonLatin } from "../../grid/intl";
import { useT } from "../../i18n";
import { occurrences } from "../albumCreditDraft";
import { artistVariants, editionVariants, useAlbumCredits } from "../AlbumArtists";
import { releaseLabel } from "../intlShared";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { SelectableCard } from "../ui/SelectableCard";
import { Spinner } from "../ui/Spinner";
import { propose, withNameEditors } from "./decisions";
import {
  applyNameMode,
  availableModes,
  hasStoredOriginalTags,
  isIntlContext,
  preferredExportDest,
  projectExportName,
  recommendedMode,
  sameSpelling,
  styleDiffParts,
} from "./nameMode";
import { ProviderIssues } from "./ReviewAlerts";

interface Request {
  id: number;
  revision: string;
  includeRules: RuleMode;
  refresh: number;
  store?: string;
  siblingLookup?: boolean;
  found?: OnlineFill;
}

// Staging and review observe the same queries. Accepting a partial result must not
// silently start a second request when the review mounts.
export function useEditionData(request: Request, release: string, enabled: boolean) {
  const { id, revision, includeRules, refresh, siblingLookup = false } = request;
  const options = {
    enabled: (query: { state: { status: string } }) => enabled && query.state.status !== "error",
    staleTime: Infinity, gcTime: 0, retry: false,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  } as const;
  const key = [id, revision, release, refresh, includeRules, request.store];
  const fill = useQuery({
    ...options,
    queryKey: ["normalize-release", ...key],
    queryFn: ({ signal }) => api.onlineFill(id, "", release, "validate", includeRules, signal, { selectedOnly: true, store: request.store }),
  });
  const names = useQuery({
    ...options,
    queryKey: ["normalize-intl", ...key, siblingLookup],
    queryFn: ({ signal }) => api.intlTitles(id, "", release, includeRules, signal, !siblingLookup, request.store),
  });
  const artists = useAlbumCredits(id, includeRules, enabled);
  return { fill, names, artists };
}

interface Props {
  request: Request;
  release: string;
  ctx: AlbumContext;
  album: AlbumTracks;
  credits: CreditEdit[];
  initialMode?: NameMode;
  onBack: () => void;
  onContinue: (defaults: (edits: CreditEdit[]) => CreditEdit[], mode: NameMode) => void;
}

export function EditionPreparation({ request, release, ctx, album, credits, initialMode, onBack, onContinue }: Props) {
  const t = useT();
  const { fill, names, artists } = useEditionData(request, release, true);
  const edition = request.found?.release_candidates.find((r) => r.id === release);
  const queries = [fill, names, artists];
  const loading = queries.some((q) => q.isFetching);
  const stale = queries.some((q) => q.data?.review_revision && q.data.review_revision !== request.revision);
  const metadata = fill.data?.chosen === release && fill.data.confirmed ? fill.data : undefined;
  const intl = names.data?.chosen === release ? names.data : undefined;
  const issues = [...(fill.data?.errors ?? []), ...(names.data?.errors ?? [])];
  const errors = queries.map((q) => q.error);
  const failed = !!issues.length || errors.some(Boolean);
  const partial = failed || !intl || !artists.data;
  const blocked = stale || !metadata;
  const retry = () => {
    if (!metadata || fill.error || fill.data?.errors.length) void fill.refetch();
    if (!intl || names.error || names.data?.errors.length) void names.refetch();
    if (!artists.data || artists.error) void artists.refetch();
  };

  const defaults = (edits: CreditEdit[]) => {
    const rows = occurrences(artists.data?.credits ?? [], edits);
    return editionVariants(rows, artistVariants(rows, intl?.artist_credits), release, "defaults", ctx.removed) ?? edits;
  };
  const rawOffers = propose(ctx, album.tracks, metadata, intl).filter(p => p.tag !== "GENRE");
  const allOffers = withNameEditors(ctx, album.tracks, rawOffers, intl);
  const fields = new Set(rawOffers.filter((p) => p.online && p.scope === "album").map((p) => p.tag));
  const titles = new Set(
    rawOffers.flatMap((p) => {
      const standard = p.tag === "TITLE" && p.online?.name_class;
      const alternate = p.intl?.tag === "TITLE" && p.intl.candidates.some((c) => !c.style_only);
      return standard || alternate ? p.ids : [];
    }),
  );
  const { allVariants } = artistVariants(occurrences(artists.data?.credits ?? [], credits), intl?.artist_credits);
  const variants = allVariants.flatMap((person) => person.choices);
  const variantCount = rawOffers.filter((p) => p.scope === "artist").length + variants.filter((c) => !c.edition_style).length;
  const styles = rawOffers.filter((p) => p.online?.name_class === "style").length;

  const hasOriginals = hasStoredOriginalTags(ctx, album.tracks);
  const modes = availableModes(allOffers, hasOriginals);
  const rec = recommendedMode(true, allOffers, hasOriginals);
  const [pickedMode, setPickedMode] = useState<NameMode | undefined>(initialMode);
  const activeMode = pickedMode && modes.includes(pickedMode) ? pickedMode : rec;
  const intlActive = isIntlContext(ctx, album.tracks, allOffers, {}, false);
  const exportDest = preferredExportDest(ctx);

  // Pick a real representative track from this album for the live mode preview
  const sampleTitle =
    allOffers.find(
      (p) =>
        p.tag === "TITLE" &&
        p.online &&
        p.online.name_class !== "warning" &&
        p.current &&
        hasNonLatin(p.current) !== hasNonLatin(p.online.value),
    ) ??
    allOffers.find((p) => p.tag === "TITLE" && p.online && p.online.name_class !== "warning" && !sameSpelling(p.current, p.online.value)) ??
    allOffers.find((p) => p.tag === "TITLE");
  const sampleVariant = sampleTitle
    ? allOffers.find((p) => p.intl?.tag === "TITLE" && p.ids.join(",") === sampleTitle.ids.join(","))
    : undefined;

  const rows = [
    {
      label: t("norm.prepFields"),
      result: String(fields.size),
      pending: fill.isFetching,
      missing: !metadata,
      warn: !!fill.error || !!fill.data?.errors.length,
    },
    {
      label: t("norm.prepTitles"),
      result: t("norm.prepCoverage", { n: titles.size, total: album.tracks.length }),
      pending: fill.isFetching || names.isFetching,
      missing: !metadata && !intl,
      warn: !!names.error || !!names.data?.errors.length,
    },
    {
      label: t("norm.prepArtists"),
      result: String(variantCount),
      pending: fill.isFetching || names.isFetching || artists.isFetching,
      missing: !metadata && (!intl || !artists.data),
      warn: !!names.error || !!artists.error || !!names.data?.errors.length,
    },
    {
      label: t("norm.prepStyle"),
      result: String(styles),
      pending: fill.isFetching,
      missing: !metadata,
      warn: !!fill.error || !!fill.data?.errors.length,
    },
  ];

  const hasNameDiffs = allOffers.some(
    (p) =>
      (p.tag === "TITLE" || p.tag === "ALBUM" || p.tag === "ARTIST" || p.tag === "ALBUMARTIST") &&
      ((p.online && !sameSpelling(p.current, p.online.value)) || p.intl?.candidates.length),
  );

  return (
    <Dialog
      enterPrimary
      open
      size="sm"
      className={!loading && !blocked && hasNameDiffs ? "norm-edition-dialog" : ""}
      onClose={onBack}
      testId="norm-edition-preparation"
      title={t(loading ? "norm.prepLoading" : blocked ? "norm.prepBlocked" : partial ? "norm.prepPartial" : "norm.prepReady")}
      subtitle={<span className="wrap-anywhere">{edition ? releaseLabel(edition, true) : release}</span>}
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onBack} data-testid="norm-edition-back">
            {t(loading ? "common.cancel" : "norm.returnToIdentify")}
          </Button>
          {!loading && !stale && !failed && (blocked || partial) && <Button onClick={retry}>{t("common.retry")}</Button>}
          {!loading && !blocked && (
            <Button
              variant="primary"
              data-testid="norm-edition-continue"
              onClick={() => onContinue(defaults, activeMode)}
            >
              {t(partial ? "norm.prepContinuePartial" : "norm.prepContinue")}
            </Button>
          )}
        </div>
      }
    >
      <div role="status" className="divide-y divide-zinc-500/20 text-sm">
        {rows.map(({ label, result, pending, missing, warn }) => (
          <div key={label} className="flex items-center gap-2 py-2">
            {pending ? (
              <Spinner />
            ) : missing || warn || stale ? (
              <TriangleAlert size={16} className="text-amber-600" aria-hidden />
            ) : (
              <CheckCircle2 size={16} className="text-green-600" aria-hidden />
            )}
            <span className="mr-auto">{label}</span>
            <strong className="tabular-nums">{pending ? t("common.loading") : missing || stale ? "—" : result}</strong>
          </div>
        ))}
      </div>

      {!loading && !blocked && hasNameDiffs && (
        <section className="mt-4 space-y-3 border-t border-zinc-500/20 pt-4" data-testid="norm-mode-picker">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{t("norm.modeHeading")}</h3>
            <Badge tone={intlActive ? "accent" : "ok"}>
              {t(intlActive ? "norm.contextIntl" : "norm.contextMono")}
            </Badge>
          </div>
          <div className="norm-mode-grid grid gap-2" role="radiogroup" aria-label={t("norm.modeHeading")}>
            {modes.map((m) => {
              const selected = activeMode === m;
              let exPrimary = sampleTitle?.current ?? "";
              let exIntl = sampleVariant?.current ?? "";
              if (sampleTitle) {
                const sim = applyNameMode(m, {}, false, allOffers, {});
                const pChoice = sim[sampleTitle.key];
                if (pChoice?.checked && pChoice.value.trim()) exPrimary = pChoice.value.trim();
                if (sampleVariant) {
                  const vChoice = sim[sampleVariant.key];
                  exIntl = vChoice?.checked ? vChoice.value.trim() : sampleVariant.current;
                }
              }
              const proj = projectExportName(
                exPrimary,
                exIntl,
                exportDest?.intl_titles ?? "intl_keep",
                ctx.intl_format,
              );
              const lostScript =
                sampleTitle &&
                sampleTitle.current &&
                !sameSpelling(exPrimary, sampleTitle.current) &&
                !sameSpelling(exIntl, sampleTitle.current) &&
                hasNonLatin(exPrimary) !== hasNonLatin(sampleTitle.current);

              return (
                <SelectableCard
                  key={m}
                  data-testid={`norm-prep-mode-${m}`}
                  data-active={selected}
                  checked={selected}
                  onSelect={() => setPickedMode(m)}
                  className="norm-mode-card flex flex-col gap-1.5 p-4 wrap-anywhere"
                >
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <span className="norm-mode-radio" aria-hidden />
                      <strong className="text-sm">{t(`norm.mode.${m}`)}</strong>
                    </span>
                    {m === rec && <Badge tone="ok">{t("norm.recommended")}</Badge>}
                  </span>
                  <span className="text-xs opacity-80">{t(`norm.modeHelp.${m}`)}</span>
                  {sampleTitle && (
                    <div className="mt-auto rounded-control bg-zinc-500/10 p-2 text-xs">
                      {intlActive ? (
                        <>
                          <div>
                            <code className="opacity-75">{"TITLE"}</code> {exPrimary || "—"}
                            {exIntl && (
                              <>
                                {" · "}
                                <code className="opacity-75">{"_INTL"}</code> {exIntl}
                              </>
                            )}
                          </div>
                          {exportDest && (
                            <div className="mt-0.5 text-green-700 dark:text-green-300">
                              <strong>{t("norm.inExportedFile")}:</strong> {proj.main || "—"}
                              {proj.original && <span className="opacity-80"> ({proj.original})</span>}
                            </div>
                          )}
                        </>
                      ) : (
                        <div>
                          <span className="opacity-75">{sampleTitle.current || "—"}</span>
                          {" → "}
                          <strong className="text-green-700 dark:text-green-300">
                            {styleDiffParts(sampleTitle.current, exPrimary).map((part, idx) =>
                              part.changed ? (
                                <mark key={idx} className="norm-diff-mark">{part.text}</mark>
                              ) : (
                                <span key={idx}>{part.text}</span>
                              ),
                            )}
                          </strong>
                        </div>
                      )}
                    </div>
                  )}
                  {lostScript && (
                    <span className="norm-mode-warning text-xs text-amber-700 dark:text-amber-300">
                      {t("norm.lostExample", { name: sampleTitle.current })}
                    </span>
                  )}
                </SelectableCard>
              );
            })}
          </div>
          {intlActive && (
            <details className="rounded-panel border border-zinc-500/25 p-2.5 text-xs">
              <summary className="cursor-pointer font-medium">{t("norm.whereOriginalGoes")}</summary>
              <p className="mt-1.5 opacity-85">{t("norm.whereOriginalGoesHelp")}</p>
            </details>
          )}
        </section>
      )}

      {!loading &&
        (stale ? (
          <p role="alert">{t("metadata.stale")}</p>
        ) : (
          <>
            {!metadata && <p role="alert">{t("metadata.unavailable")}</p>}
            {names.data?.chosen && !intl && <p role="alert">{t("metadata.different")}</p>}
            <ProviderIssues issues={issues} errors={errors} partial={!!metadata} retry={retry} testId="norm-prep-issues" />
          </>
        ))}
    </Dialog>
  );
}
