import { Radio } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export function SimilarMusic({ trackId, artist, title, compact }: { compact?: boolean; trackId: number; artist?: string; title: string }) {
  const t = useT();
  const search = useMutation({
    mutationFn: (kind: "artist" | "recording") => api.similarMusic(trackId, kind),
    retry: false,
  });
  const result = search.data;
  return <details className={compact ? "min-w-0 text-xs open:px-2" : "min-w-0 px-2 py-1 text-xs"} data-testid="similar-music">
    <summary title={t("similar.open")} className={compact
      ? "absolute top-1 right-0 cursor-pointer list-none rounded p-1.5 hover:bg-zinc-200 dark:hover:bg-zinc-800"
      : "link cursor-pointer"}>
      {compact ? <><Radio size={16} aria-hidden /><span className="sr-only">{t("similar.open")} · {title}</span></> : t("similar.open")}
    </summary>
    <div className="my-2 space-y-2 rounded border border-zinc-300 p-3 dark:border-zinc-700">
      <p>{[artist, title].filter(Boolean).join(" · ")}</p>
      <p>{t("similar.privacy")}</p>
      <div className="flex flex-wrap gap-2">
        {(["artist", "recording"] as const).map(kind =>
          <Button size="sm" key={kind} aria-pressed={search.variables === kind}
            disabled={search.isPending} onClick={() => search.mutate(kind)}>{t(`similar.${kind}`)}</Button>)}
      </div>
      <div role="status">
        {search.isPending && t("common.loading")}
        {search.error?.message}
        {result && !result.items.length && t(result.matched ? "similar.none" : "similar.unknown")}
      </div>
      {result && result.items.length > 0 && <>
        <p>{t(search.variables === "artist" ? "similar.artist" : "similar.recording")} · {t("similar.source")}</p>
        <div className="grid gap-2 sm:grid-cols-2">
          {result.items.map(item => <a key={item.id} className="link break-words"
            href={`https://musicbrainz.org/${search.variables}/${item.id}`} target="_blank" rel="noopener noreferrer">
            {item.name}{item.detail && ` · ${item.detail}`} ↗
          </a>)}
        </div>
      </>}
    </div>
  </details>;
}
