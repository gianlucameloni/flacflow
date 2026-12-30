import { useEditionMarkets } from "./EditionMarkets";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageUp, Search, ZoomIn } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "../api/client";
import type { AlbumContext, RuleMode } from "../api/normalization";
import type { CoverCandidate, CoverSearchResult, PreparedCover } from "../api/types";
import { type ReviewBodyProps, useDraftPart } from "./reviewDraft";
import { toastUndoable } from "../hooks/useHistory";
import { fmtSize, translate, useT } from "../i18n";
import { toast } from "./Toast";
import { ProviderIssues } from "./normalize/ReviewAlerts";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Spinner } from "./ui/Spinner";

type Real = PreparedCover;
type FolderCover = AlbumContext["current_cover"];
function coverSize(pic: NonNullable<FolderCover>) {
  return `${pic.width}×${pic.height} · ${fmtSize(pic.size)}`;
}
const PAGE = 8;

const providerName = (p: CoverSearchResult["errors"][number]["provider"]) => translate(`coverSearch.provider.${p}`);
const scopeName = (c: CoverCandidate) => translate(`coverSearch.scope.${c.scope}`);

const bigger = (a: Real, b: Real) => a.width * a.height - b.width * b.height || (a.bytes ?? 0) - (b.bytes ?? 0);

/**
 * Body of the `cover` review (DESIGN 18.2, 18.9): search Cover Art Archive for specific editions and release groups
 * and pick one: it becomes the front cover of the whole album through the overlay, as one undoable change.
 * Only local previews of complete, verified originals can be selected.
 */
export function CoverReview({ albumId, onClose, release, setParts, includeRules, folderCover }: ReviewBodyProps & { includeRules?: RuleMode; folderCover?: FolderCover }) {
  const t = useT();
  const qc = useQueryClient();
  const [previous, setPrevious] = useState(release);
  const [submitted, setSubmitted] = useState("");
  const [text, setText] = useState<string | null>(null);
  const [picked, setPicked] = useState<(CoverCandidate & Real) | null>(null);
  const [kept, setKept] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [extra, setExtra] = useState(0);
  const [pinning, setPinning] = useState(false);
  useEffect(() => {
    if (!picked) return;
    let active = true;
    const renew = () => {
      void api.pinCover(albumId, picked.candidate_id, picked.sha256).then(() => {
        if (active) setPinning(false);
      }).catch(() => {
        if (!active) return;
        setPicked(null);
        setComparing(false);
        setPinning(false);
        toast(translate("coverSearch.expired"), "error");
        void qc.invalidateQueries({ queryKey: ["artwork", albumId, picked.candidate_id] });
      });
    };
    renew();
    const timer = window.setInterval(renew, 300000);
    return () => {
      active = false;
      window.clearInterval(timer);
      void api.pinCover(albumId, picked.candidate_id).catch(() => {});
    };
  }, [albumId, picked, qc]);
  const [comparing, setComparing] = useState(false);
  if (previous !== release) {
    setPrevious(release);
    setKept(false);
    setLimit(PAGE);
    setExtra(0);
    setPinning(false);
    setPicked(null);
    setComparing(false);
  }
  const q = useQuery({
    queryKey: ["cover-search", albumId, submitted, release, includeRules],
    queryFn: () => api.coverSearch(albumId, submitted, release, includeRules),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const markets = useEditionMarkets([], null, { covers: true, resultsAt: q.dataUpdatedAt });
  const data = q.data;
  const existing = data?.current ?? folderCover;
  const busy = q.isFetching;
  const allMain = (data?.candidates ?? []).filter((c) => !c.unrelated);
  const others = (data?.candidates ?? []).filter((c) => c.unrelated);
  const main = allMain.slice(0, limit);
  const visible = busy ? [] : [...main, ...others.slice(0, extra)];
  const prepared = useQueries({
    queries: visible.map((c) => ({
      queryKey: ["artwork", albumId, c.candidate_id],
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const result = await api.prepareCover(albumId, c.candidate_id, signal);
        const image = new Image();
        image.src = api.preparedUrl(albumId, c.candidate_id, result.sha256, true);
        try {
          await image.decode();
        } catch {
          throw new Error(translate("coverSearch.imageUnavailable"));
        }
        return result;
      },
      retry: false,
      staleTime: Infinity,
      gcTime: 0,
    })),
  });
  const resultFor = (c: CoverCandidate) => prepared[visible.indexOf(c)];
  const realOfCand = (c: CoverCandidate) => resultFor(c)?.data ?? null;
  const measured = main.map(realOfCand).filter((r) => r !== null);
  const best = measured.reduce<Real | null>((m, r) => (m && bigger(m, r) >= 0 ? m : r), null);
  const isLargest = (r: Real | null) => measured.length > 1 && !!r && !!best && bigger(r, best) === 0;

  const showOffers = data?.review_revision && !picked && !kept && measured.length > 0;
  const selection = picked && !pinning ? { provider: picked.provider, candidate_id: picked.candidate_id, sha256: picked.sha256 } : undefined;
  useDraftPart(setParts, "cover", {
    review_revision: data?.review_revision, saved_release: data?.saved_release, busy: busy || pinning, nested: comparing, edited: !!picked,
    cover: selection,
  });
  const apply = useMutation({
    mutationFn: (c: CoverCandidate & Real) => api.coverSearchApply(albumId, { candidate_id: c.candidate_id, sha256: c.sha256, provider: c.provider }),
    onSuccess: (r, c) => {
      void qc.invalidateQueries();
      toastUndoable(qc, r, translate("coverSearch.applied", { provider: providerName(c.provider) }));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const next = (text ?? data?.query ?? "").trim();
    setPicked(null);
    setPinning(false);
    setKept(false);
    setLimit(PAGE);
    setExtra(0);
    if (next === submitted) void q.refetch();
    else setSubmitted(next);
  };

  const realLabel = (r: Real) => `${r.width}×${r.height}${r.bytes ? ` · ${fmtSize(r.bytes)}` : ""}`;
  const renderCard = (c: CoverCandidate, i: number, section: string) => {
    const real = realOfCand(c);
    const task = resultFor(c);
    if (!real) return (
      <div key={c.candidate_id} className="min-w-0 rounded-control border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="cover-pending">
        <div className="mb-1 grid aspect-square place-content-center rounded-chip bg-zinc-100 p-2 text-center dark:bg-zinc-800">
          {task?.error ? <ProviderIssues image testId="cover-image-error" errors={[task.error]}
            busy={task.isFetching} retry={()=>void task.refetch()} /> : <span>{t("coverSearch.preparing")}</span>}
        </div>
        <Badge>{providerName(c.provider)}</Badge>
        <div className="truncate">{c.title}</div>
      </div>
    );
    return (
      <div key={c.candidate_id} className="flex min-w-0 flex-col gap-1">
      <button
        type="button"
        aria-pressed={picked?.candidate_id === c.candidate_id}
        className={`rounded-control border p-2 text-left text-xs hover:border-indigo-500 ${picked?.candidate_id === c.candidate_id ? "border-indigo-600 ring-2 ring-indigo-400" : "border-zinc-200 dark:border-zinc-700"}`}
        onClick={() => {
          const deselect = picked?.candidate_id === c.candidate_id;
          setPinning(!deselect);
          setKept(deselect);
          setPicked(deselect ? null : { ...c, ...real });
        }}
        data-testid="cover-candidate"
        data-section={section}
        data-index={i}
      >
        <img src={api.preparedUrl(albumId, c.candidate_id, real.sha256, true)} alt="" referrerPolicy="no-referrer" className="mb-1 aspect-square w-full rounded-chip bg-zinc-200 object-cover dark:bg-zinc-800" />
        <div className="mb-1 flex flex-wrap items-center gap-1">
          <Badge tone="info">{providerName(c.provider)}</Badge>
          <Badge>{scopeName(c)}</Badge>
          {c.reference_match && <Badge tone="ok">{t("metadata.exact")}</Badge>}
          {isLargest(real) && (
            <Badge tone="ok" title={t("coverSearch.largestHint")} data-testid="cover-largest">
              {t("coverSearch.largest")}
            </Badge>
          )}
        </div>
        <div className="mb-1 flex flex-wrap items-center gap-1" data-testid="cover-size">
          <span className="tabular-nums text-zinc-600 dark:text-zinc-300">{realLabel(real)} · {real.format.toUpperCase()}</span>
          {real && real.width !== real.height && <Badge tone="warn">{t("coverSearch.notSquare")}</Badge>}
        </div>
        <div className="truncate font-medium" title={c.title}>
          {c.title}
        </div>
        <div className="truncate text-zinc-500 dark:text-zinc-400" title={c.artist}>
          {c.artist}
        </div>
        {c.year && <div className="text-zinc-500 dark:text-zinc-400">{c.year}</div>}
        {c.tracks_mismatch && c.tracks !== null && (
          <Badge tone="warn" className="mt-1">
            {t("coverSearch.mismatch", { n: c.tracks, total: data?.album_tracks ?? 0 })}
          </Badge>
        )}
      </button>
      {c.provider === "itunes" && c.store_url && (
        <a className="link text-xs" href={c.store_url} target="_blank" rel="noopener noreferrer">{t("settingsSec.itunesAlbum")}</a>
      )}
      </div>
    );
  };

  if (comparing && picked) {
    return (
      <CoverComparison
        albumId={albumId}
        current={data?.current ?? null}
        folderCover={folderCover}
        candidate={picked}
        candidateSize={realLabel(picked)}
        onClose={() => setComparing(false)}
      />
    );
  }

  return (
    <div className="flex min-h-full flex-col" data-testid="cover-search-dialog">
      <div className="flex-1 space-y-3">
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("coverSearch.help")}</p>
        <form className="flex gap-2" onSubmit={submit}>
          <input
            className="input min-w-0 flex-1"
            value={text ?? data?.query ?? ""}
            aria-label={t("coverSearch.query")}
            data-testid="cover-search-input"
            onChange={(e) => setText(e.target.value)}
          />
          <Button type="submit" icon={Search} disabled={busy} data-testid="cover-search-go">
            {t("coverSearch.search")}
          </Button>
        </form>
        {data && (
          <div className="flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400" data-testid="cover-search-current">
            {data.current ? <img src={api.pictureUrl(data.current.hash, 128)} alt="" className="h-12 w-12 rounded-chip object-cover" /> : null}
            <span>
              {t("coverSearch.current")}:{" "}
              {existing ? coverSize(existing) : t("coverSearch.currentNone")}
            </span>
            {existing && existing.width !== existing.height && <Badge tone="warn">{t("coverSearch.notSquare")}</Badge>}
          </div>
        )}
        {busy && (
          <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
            <Spinner /> {t("coverSearch.searching")}
          </p>
        )}
        {markets.controls}
        <ProviderIssues testId="cover-search-errors" partial={!!data?.candidates.length} busy={busy}
          retry={()=>void q.refetch()} errors={[q.error]} issues={data?.errors.map(e=>({source:e.provider,error:e.error}))}/>
        {data && !busy && !q.error && !data.errors.length && data.candidates.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("coverSearch.empty")}</p>}
        {data && !busy && (
          <>
            {visible.length > 0 && <p role="status" className="text-xs tabular-nums">{t("coverSearch.progress", { n: prepared.filter((p) => p.data).length, total: visible.length })}</p>}
            <div className={`grid grid-cols-2 gap-3 rounded-control ${showOffers ? "norm-attention" : ""}`}>
              {main.map((c, i) => renderCard(c, i, "main"))}
            </div>
            {limit < allMain.length && <Button onClick={() => setLimit(limit + PAGE)}>{t("coverSearch.more")}</Button>}
          </>
        )}
        {data && !busy && others.length > 0 && (
          <details className="rounded-control border border-zinc-200 p-2 dark:border-zinc-700" data-testid="cover-others" onToggle={(e) => { if (e.currentTarget.open && !extra) setExtra(PAGE); }}>
            <summary className="cursor-pointer text-sm text-zinc-600 dark:text-zinc-300" title={t("coverSearch.othersHint")}>
              {t("coverSearch.others", { n: others.length })}
            </summary>
            <div className="mt-2 grid grid-cols-2 gap-3">{others.slice(0, extra).map((c, i) => renderCard(c, i, "others"))}</div>
            {extra > 0 && extra < others.length && <Button onClick={() => setExtra(extra + PAGE)}>{t("coverSearch.more")}</Button>}
          </details>
        )}
      </div>
      <div className="sticky -bottom-4 -mx-5 -mb-4 mt-3 flex flex-wrap justify-end gap-2 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        <Button icon={ZoomIn} disabled={!selection || apply.isPending} onClick={() => setComparing(true)} data-testid="cover-compare-open">
          {t("coverSearch.compare")}
        </Button>
        {picked && <Button onClick={() => { setKept(true); setPicked(null); setPinning(false); }}>{t("coverSearch.keep")}</Button>}
        {!data?.review_revision && <Button variant="primary" icon={ImageUp} disabled={!selection || apply.isPending} onClick={() => picked && apply.mutate(picked)} data-testid="cover-search-apply">
          {t("coverSearch.apply")}
        </Button>}
      </div>
    </div>
  );
}

function CoverComparison({ albumId, current, folderCover, candidate, candidateSize, onClose }: {
  albumId: number;
  current: CoverSearchResult["current"];
  folderCover?: FolderCover;
  candidate: CoverCandidate & Real;
  candidateSize: string;
  onClose: () => void;
}) {
  const t = useT();
  const [zoom, setZoom] = useState(100);
  const album = useQuery({ queryKey: ["album-tracks", albumId], queryFn: () => api.albumTracks(albumId), enabled: !current && !folderCover });
  const folder = !current && (folderCover || album.data?.album.cover === "file");
  const currentUrl = current ? api.pictureUrl(current.hash, 0) : folder ? api.coverUrl(albumId, 0) : undefined;
  const existing = current ?? folderCover;
  const currentSize = existing ? coverSize(existing) : undefined;

  return (
    <section className="space-y-4" data-testid="cover-comparison">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">{t("coverSearch.compare")}</h3>
        <Button size="sm" onClick={onClose} data-testid="cover-compare-back">{t("coverSearch.backToResults")}</Button>
      </div>
      <div className="flex items-end gap-3">
        <Field label={t("coverSearch.sharedZoom")}>
          <input
            type="range"
            min={100}
            max={400}
            step={25}
            value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))}
            aria-valuetext={`${zoom}%`}
          />
        </Field>
        <output className="w-12 self-center text-right text-xs tabular-nums">{zoom}%</output>
        <Button size="sm" onClick={() => setZoom(100)} disabled={zoom === 100}>{t("coverSearch.resetZoom")}</Button>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <ComparisonImage
          title={t("coverSearch.current")}
          source={current ? t("coverSearch.embeddedSource") : folder ? t("coverSearch.folderSource") : undefined}
          size={currentSize}
          url={currentUrl}
          zoom={zoom}
          empty={album.isLoading && !current ? t("common.loading") : t("coverSearch.currentNone")}
        />
        <ComparisonImage
          title={candidate.title}
          source={`${providerName(candidate.provider)} · ${scopeName(candidate)}`}
          size={candidateSize}
          url={api.preparedUrl(albumId, candidate.candidate_id, candidate.sha256)}
          zoom={zoom}
        />
      </div>
    </section>
  );
}

function ComparisonImage({ title, source, size, url, zoom, empty }: {
  title: string;
  source?: string;
  size?: string;
  url?: string;
  zoom: number;
  empty?: string;
}) {
  const t = useT();
  const [loaded, setLoaded] = useState<string>();
  const [failed, setFailed] = useState<string>();
  const [naturalSize, setNaturalSize] = useState<string>();
  const src = failed === url ? undefined : url;
  return (
    <figure className="min-w-0 space-y-1">
      <div className="relative grid aspect-square place-items-center overflow-hidden rounded-control border border-zinc-200 bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-800">
        {src ? (
          <img
            key={src}
            src={src}
            alt={title}
            referrerPolicy="no-referrer"
            className="absolute inset-0 h-full w-full object-contain"
            style={{ transform: `scale(${zoom / 100})` }}
            hidden={loaded !== src}
            onLoad={(e) => {
              const image = e.currentTarget;
              void image.decode().then(() => {
                if (!size) setNaturalSize(`${image.naturalWidth}×${image.naturalHeight}`);
                setLoaded(src);
              }).catch(() => setFailed(src));
            }}
            onError={() => setFailed(src)}
            data-testid="cover-comparison-image"
          />
        ) : <p className="px-2 text-center text-sm text-zinc-500 dark:text-zinc-400">{empty ?? t("coverSearch.imageUnavailable")}</p>}
      </div>
      <figcaption className="space-y-0.5 text-sm">
        <p className="font-medium">{title}</p>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {[source, naturalSize ?? size].filter(Boolean).join(" · ")}
        </p>
      </figcaption>
    </figure>
  );
}
