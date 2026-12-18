import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, TriangleAlert } from "lucide-react";
import { api } from "../../api/client";
import type { CreditEdit } from "../../api/artistCredits";
import type { AlbumContext } from "../../api/normalization";
import type { AlbumTracks, OnlineFill } from "../../api/types";
import { useT } from "../../i18n";
import { occurrences } from "../albumCreditDraft";
import { artistVariants, editionVariants, useAlbumCredits } from "../AlbumArtists";
import { releaseLabel } from "../intlShared";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { propose } from "./decisions";
import { ProviderIssues } from "./ReviewAlerts";

interface Request {
  id: number;
  revision: string;
  includeRules: boolean;
  refresh: number;
  found?: OnlineFill;
}

// Staging and review observe the same queries. Accepting a partial result must not
// silently start a second request when the review mounts.
export function useEditionData(request: Request, release: string, enabled: boolean) {
  const { id, revision, includeRules, refresh } = request;
  const options = {
    enabled: (query: { state: { status: string } }) => enabled && query.state.status !== "error",
    staleTime: Infinity, gcTime: 0, retry: false,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  } as const;
  const key = [id, revision, release, refresh, includeRules];
  const fill = useQuery({
    ...options,
    queryKey: ["normalize-release", ...key],
    queryFn: ({ signal }) => api.onlineFill(id, "", release, "validate", includeRules, signal, true),
  });
  const names = useQuery({
    ...options,
    queryKey: ["normalize-intl", ...key],
    queryFn: ({ signal }) => api.intlTitles(id, "", release, includeRules, signal, true),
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
  onBack: () => void;
  onContinue: (defaults: (edits: CreditEdit[]) => CreditEdit[]) => void;
}

export function EditionPreparation({ request, release, ctx, album, credits, onBack, onContinue }: Props) {
  const t = useT();
  const { fill, names, artists } = useEditionData(request, release, true);
  const edition = request.found?.release_candidates.find(r => r.id === release);
  const queries = [fill, names, artists];
  const loading = queries.some(q => q.isFetching);
  const stale = queries.some(q => q.data?.review_revision && q.data.review_revision !== request.revision);
  const metadata = fill.data?.chosen === release && fill.data.confirmed ? fill.data : undefined;
  const intl = names.data?.chosen === release ? names.data : undefined;
  const issues = [...(fill.data?.errors ?? []), ...(names.data?.errors ?? [])];
  const errors = queries.map(q => q.error);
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
  const offers = propose(ctx, album.tracks, metadata, intl);
  const fields = new Set(offers.filter(p => p.online && p.scope === "album").map(p => p.tag));
  const titles = new Set(offers.flatMap(p => {
    const standard = p.tag === "TITLE" && p.online?.name_class;
    const alternate = p.intl?.tag === "TITLE" && p.intl.candidates.some(c => !c.style_only);
    return standard || alternate ? p.ids : [];
  }));
  const { allVariants } = artistVariants(occurrences(artists.data?.credits ?? [], credits), intl?.artist_credits);
  const variants = allVariants.flatMap(person => person.choices);
  const variantCount = offers.filter(p => p.scope === "artist").length +
    variants.filter(c => !c.edition_style).length;
  const styles = offers.filter(p => p.online?.name_class === "style").length;
  const rows = [
    { label: t("norm.prepFields"), result: String(fields.size), pending: fill.isFetching,
      missing: !metadata, warn: !!fill.error || !!fill.data?.errors.length },
    { label: t("norm.prepTitles"), result: t("norm.prepCoverage", { n: titles.size, total: album.tracks.length }),
      pending: fill.isFetching || names.isFetching, missing: !metadata && !intl, warn: !!names.error || !!names.data?.errors.length },
    { label: t("norm.prepArtists"), result: String(variantCount), pending: fill.isFetching || names.isFetching || artists.isFetching,
      missing: !metadata && (!intl || !artists.data), warn: !!names.error || !!artists.error || !!names.data?.errors.length },
    { label: t("norm.prepStyle"), result: String(styles), pending: fill.isFetching,
      missing: !metadata, warn: !!fill.error || !!fill.data?.errors.length },
  ];
  return (
    <Dialog open size="sm" onClose={onBack} testId="norm-edition-preparation"
      title={t(loading ? "norm.prepLoading" : blocked ? "norm.prepBlocked" : partial ? "norm.prepPartial" : "norm.prepReady")}
      subtitle={<span className="wrap-anywhere">{edition ? releaseLabel(edition, true) : release}</span>}
      footer={<div className="flex flex-wrap justify-end gap-2">
        <Button onClick={onBack} data-testid="norm-edition-back">{t(loading ? "common.cancel" : "norm.returnToIdentify")}</Button>
        {!loading && !stale && !failed && (blocked || partial) && <Button onClick={retry}>{t("common.retry")}</Button>}
        {!loading && !blocked && <Button variant="primary" data-testid="norm-edition-continue" onClick={() => onContinue(defaults)}>
          {t(partial ? "norm.prepContinuePartial" : "norm.prepContinue")}
        </Button>}
      </div>}>
      <div role="status" className="divide-y divide-zinc-500/20 text-sm">
        {rows.map(({ label, result, pending, missing, warn }) => (
          <div key={label} className="flex items-center gap-2 py-2">
            {pending ? <Spinner /> : missing || warn || stale ?
              <TriangleAlert size={16} className="text-amber-600" aria-hidden /> :
              <CheckCircle2 size={16} className="text-emerald-600" aria-hidden />}
            <span className="mr-auto">{label}</span>
            <strong className="tabular-nums">{pending ? t("common.loading") : missing || stale ? "—" : result}</strong>
          </div>
        ))}
      </div>
      {!loading && (stale ? <p role="alert">{t("metadata.stale")}</p> : <>
        {!metadata && <p role="alert">{t("metadata.unavailable")}</p>}
        {names.data?.chosen && !intl && <p role="alert">{t("metadata.different")}</p>}
        <ProviderIssues issues={issues} errors={errors} partial={!!metadata} retry={retry} testId="norm-prep-issues" />
      </>)}
    </Dialog>
  );
}
