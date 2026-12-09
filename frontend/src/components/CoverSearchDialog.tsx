import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageUp, Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { CoverCandidate } from "../api/types";
import { formatBytes } from "../grid/tags";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, translate, useT } from "../i18n";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

/** «Find a better cover…»: opens the search dialog for an album (DESIGN 18.2). */
export function CoverSearchButton({ albumId }: { albumId: number }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" icon={ImageUp} onClick={() => setOpen(true)} title={t("coverSearch.buttonHint")} data-testid="cover-search-open">
        {t("coverSearch.button")}
      </Button>
      {open && <CoverSearchDialog albumId={albumId} onClose={() => setOpen(false)} />}
    </>
  );
}

const providerName = (p: CoverCandidate["provider"]) => translate(`coverSearch.provider.${p}`);

/**
 * Search cover candidates online (iTunes, Deezer, Cover Art Archive) and pick one: it becomes the front cover of the
 * whole album through the overlay, as one undoable change. Thumbnails load straight from the providers' CDNs.
 */
export function CoverSearchDialog({ albumId, onClose }: { albumId: number; onClose: () => void }) {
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

  const apply = useMutation({
    mutationFn: (c: CoverCandidate) => api.coverSearchApply(albumId, { full_url: c.full_url, provider: c.provider }),
    onSuccess: (_d, c) => {
      void qc.invalidateQueries();
      toastUndoable(qc, translate("coverSearch.applied", { provider: providerName(c.provider) }));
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

  const size = (c: CoverCandidate) =>
    c.width && c.height ? (c.exact ? `${c.width}×${c.height}` : t("coverSearch.upTo", { w: c.width, h: c.height })) : "";

  return (
    <Dialog
      open
      onClose={onClose}
      busy={apply.isPending}
      title={t("coverSearch.title")}
      size="lg"
      testId="cover-search-dialog"
      footer={
        <>
          <Button onClick={onClose} disabled={apply.isPending}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" icon={ImageUp} disabled={!picked || apply.isPending} onClick={() => picked && apply.mutate(picked)} data-testid="cover-search-apply">
            {t("coverSearch.apply")}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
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
              {data.current ? `${data.current.width}×${data.current.height} · ${formatBytes(data.current.size)}` : t("coverSearch.currentNone")}
            </span>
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
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
            {data.candidates.map((c) => (
              <button
                key={c.id}
                type="button"
                aria-pressed={picked?.id === c.id}
                className={`rounded-md border p-2 text-left text-xs hover:border-indigo-500 ${picked?.id === c.id ? "border-indigo-600 ring-2 ring-indigo-400" : "border-zinc-200 dark:border-zinc-700"}`}
                onClick={() => setPicked(c)}
                data-testid="cover-candidate"
              >
                <img src={c.thumb_url} alt="" loading="lazy" referrerPolicy="no-referrer" className="mb-1 aspect-square w-full rounded bg-zinc-200 object-cover dark:bg-zinc-800" />
                <div className="mb-1 flex flex-wrap items-center gap-1">
                  <Badge tone="info">{providerName(c.provider)}</Badge>
                  {size(c) && <span className="tabular-nums text-zinc-600 dark:text-zinc-300">{size(c)}</span>}
                </div>
                <div className="truncate font-medium" title={c.title}>
                  {c.title}
                </div>
                <div className="truncate text-zinc-500 dark:text-zinc-400">{[c.artist, c.year].filter(Boolean).join(" · ")}</div>
                {c.tracks_mismatch && c.tracks !== null && (
                  <Badge tone="warn" className="mt-1">
                    {t("coverSearch.mismatch", { n: c.tracks, total: data.album_tracks })}
                  </Badge>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    </Dialog>
  );
}
