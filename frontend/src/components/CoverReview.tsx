import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageUp, Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { CoverCandidate, CoverProbe } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { fmtSize, tMsg, translate, useT } from "../i18n";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

type Real = { width: number; height: number; bytes: number | null };

/** One card: the candidates it stands for (identical results of one provider are shown once, with "×n"). */
type Group = { head: CoverCandidate; n: number; real: Real | null };

const providerName = (p: CoverCandidate["provider"]) => translate(`coverSearch.provider.${p}`);

const realOf = (p: CoverProbe | undefined): Real | null => (p && "width" in p ? { width: p.width, height: p.height, bytes: p.bytes } : null);

/** Merge candidates that are the same image: same provider and URL, same thumbnail and real size, or same real size and bytes. */
function group(list: CoverCandidate[], real: (c: CoverCandidate) => Real | null): Group[] {
  const out: Group[] = [];
  const seen = new Map<string, Group>();
  for (const c of list) {
    const r = real(c);
    const keys = [`${c.provider}|${c.full_url}`];
    if (r) {
      keys.push(`${c.provider}|${r.width}x${r.height}|${c.thumb_url}`);
      if (r.bytes) keys.push(`${c.provider}|${r.width}x${r.height}|${r.bytes}`);
    }
    const hit = keys.map((k) => seen.get(k)).find(Boolean);
    if (hit) {
      hit.n += 1;
      keys.forEach((k) => seen.set(k, hit));
      continue;
    }
    const g: Group = { head: c, n: 1, real: r };
    out.push(g);
    keys.forEach((k) => seen.set(k, g));
  }
  return out;
}

const bigger = (a: Real, b: Real) => a.width * a.height - b.width * b.height || (a.bytes ?? 0) - (b.bytes ?? 0);

/**
 * Body of the `cover` review (DESIGN 18.2, 18.9): search cover candidates online (iTunes, Deezer, Cover Art Archive)
 * and pick one: it becomes the front cover of the whole album through the overlay, as one undoable change.
 * Thumbnails load straight from the providers' CDNs.
 */
export function CoverReview({ albumId, onClose }: { albumId: number; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [submitted, setSubmitted] = useState("");
  const [text, setText] = useState<string | null>(null);
  const [picked, setPicked] = useState<CoverCandidate | null>(null);
  const q = useQuery({
    queryKey: ["cover-search", albumId, submitted],
    queryFn: () => api.coverSearch(albumId, submitted),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const data = q.data;
  const busy = q.isFetching;
  // the real size of every candidate, read by the server from the start of each image (one request)
  const probeItems = (data?.candidates ?? []).slice(0, 30).map((c) => ({ provider: c.provider, full_url: c.full_url }));
  const probe = useQuery({
    queryKey: ["cover-probe", probeItems.map((i) => i.full_url)],
    queryFn: () => api.coverProbe(probeItems),
    enabled: !!data && !busy && probeItems.length > 0,
    retry: false,
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
  const measuring = !!data && !busy && probeItems.length > 0 && probe.isPending;
  const realByUrl = new Map((probe.data?.results ?? []).map((r) => [r.full_url, realOf(r)] as const));
  const realOfCand = (c: CoverCandidate) => realByUrl.get(c.full_url) ?? null;
  const groups = group(data?.candidates ?? [], realOfCand);
  const main = groups.filter((g) => !g.head.unrelated);
  const others = groups.filter((g) => g.head.unrelated);
  const measured = main.filter((g) => g.real);
  const best = measured.reduce<Real | null>((m, g) => (m && bigger(m, g.real!) >= 0 ? m : g.real), null);
  const isLargest = (g: Group) => measured.length > 1 && !!g.real && !!best && bigger(g.real, best) === 0;

  const apply = useMutation({
    mutationFn: (c: CoverCandidate) => api.coverSearchApply(albumId, { full_url: c.full_url, provider: c.provider }),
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
    if (next === submitted) void q.refetch();
    else setSubmitted(next);
  };

  const upTo = (c: CoverCandidate) =>
    c.width && c.height ? (c.exact ? `${c.width}×${c.height}` : t("coverSearch.upTo", { w: c.width, h: c.height })) : "";
  const realLabel = (r: Real) => `${r.width}×${r.height}${r.bytes ? ` · ${fmtSize(r.bytes)}` : ""}`;
  const sizeLine = (g: Group) => (g.real ? realLabel(g.real) : measuring ? t("coverSearch.measuring") : upTo(g.head) || t("coverSearch.sizeUnknown"));

  const renderCard = (g: Group, i: number, section: string) => {
    const c = g.head;
    return (
      <button
        key={c.id}
        type="button"
        aria-pressed={picked?.id === c.id}
        className={`rounded-md border p-2 text-left text-xs hover:border-indigo-500 ${picked?.id === c.id ? "border-indigo-600 ring-2 ring-indigo-400" : "border-zinc-200 dark:border-zinc-700"}`}
        onClick={() => setPicked(c)}
        data-testid="cover-candidate"
        data-section={section}
        data-index={i}
      >
        <img src={c.thumb_url} alt="" loading="lazy" referrerPolicy="no-referrer" className="mb-1 aspect-square w-full rounded bg-zinc-200 object-cover dark:bg-zinc-800" />
        <div className="mb-1 flex flex-wrap items-center gap-1">
          <Badge tone="info">{providerName(c.provider)}</Badge>
          {g.n > 1 && (
            <span className="font-medium text-zinc-600 dark:text-zinc-300" title={t("coverSearch.copies", { n: g.n, provider: providerName(c.provider) })} data-testid="cover-copies">
              ×{g.n}
            </span>
          )}
          {isLargest(g) && (
            <Badge tone="ok" title={t("coverSearch.largestHint")} data-testid="cover-largest">
              {t("coverSearch.largest")}
            </Badge>
          )}
        </div>
        <div className="mb-1 flex flex-wrap items-center gap-1" data-testid="cover-size">
          <span className="tabular-nums text-zinc-600 dark:text-zinc-300">{sizeLine(g)}</span>
          {g.real && g.real.width !== g.real.height && <Badge tone="warn">{t("coverSearch.notSquare")}</Badge>}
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
    );
  };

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
            {data.current ? <img src={api.pictureUrl(data.current.hash, 128)} alt="" className="h-12 w-12 rounded object-cover" /> : null}
            <span>
              {t("coverSearch.current")}:{" "}
              {data.current ? `${data.current.width}×${data.current.height} · ${fmtSize(data.current.size)}` : t("coverSearch.currentNone")}
            </span>
            {data.current && data.current.width !== data.current.height && <Badge tone="warn">{t("coverSearch.notSquare")}</Badge>}
          </div>
        )}
        {busy && (
          <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400" role="status">
            <Spinner /> {t("coverSearch.searching")}
          </p>
        )}
        {q.error && <Alert tone="error">{q.error.message}</Alert>}
        {data && !busy && data.errors.length > 0 && (
          <ul className="text-xs text-amber-700 dark:text-amber-400" data-testid="cover-search-errors">
            {data.errors.map((e) => (
              <li key={e.provider}>{t("coverSearch.providerError", { provider: providerName(e.provider), error: tMsg(e.error) })}</li>
            ))}
          </ul>
        )}
        {data && !busy && data.candidates.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("coverSearch.empty")}</p>}
        {data && !busy && (
          <div className="grid grid-cols-2 gap-3">{main.map((g, i) => renderCard(g, i, "main"))}</div>
        )}
        {data && !busy && others.length > 0 && (
          <details className="rounded-md border border-zinc-200 p-2 dark:border-zinc-700" data-testid="cover-others">
            <summary className="cursor-pointer text-sm text-zinc-600 dark:text-zinc-300" title={t("coverSearch.othersHint")}>
              {t("coverSearch.others", { n: others.length })}
            </summary>
            <div className="mt-2 grid grid-cols-2 gap-3">{others.map((g, i) => renderCard(g, i, "others"))}</div>
          </details>
        )}
      </div>
      <div className="sticky -bottom-4 -mx-5 -mb-4 mt-3 flex justify-end gap-2 border-t border-zinc-200 bg-white px-5 py-3 dark:border-zinc-700 dark:bg-zinc-900">
        <Button onClick={onClose} disabled={apply.isPending} data-testid="review-close">
          {t("common.cancel")}
        </Button>
        <Button variant="primary" icon={ImageUp} disabled={!picked || apply.isPending} onClick={() => picked && apply.mutate(picked)} data-testid="cover-search-apply">
          {t("coverSearch.apply")}
        </Button>
      </div>
    </div>
  );
}
