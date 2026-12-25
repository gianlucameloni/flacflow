import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, ExternalLink, Radio, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { SimilarLinks, SimilarResult } from "../api/types";
import { useLang, useT } from "../i18n";
import { providers, searchLink, similarCsv, similarKey, similarName, sourceNames } from "./similarLinks";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function SimilarMusic({ kind, artist, album, load }: {
  kind: "artist" | "album"; artist: string; album?: string; load: () => Promise<SimilarResult>;
}) {
  const t = useT();
  const lang = useLang();
  const search = useMutation({ mutationFn: load, retry: false });
  const [links, setLinks] = useState<Record<string, SimilarLinks>>({});
  const [checked, setChecked] = useState(0);
  const items = search.data?.items;
  const merged = !!items?.some(item => item.sources.includes("lastfm"));
  const lastfm = useQuery({ queryKey: ["lastfm"], queryFn: api.lastfm, staleTime: 60_000 }).data;
  const usesLastfm = !!lastfm?.suggestions && lastfm.api_key !== "none";

  // MusicBrainz takes one request per second, so the pages arrive one item at a time.
  useEffect(() => {
    if (!items) return;
    const stop = new AbortController();
    setLinks({});
    setChecked(0);
    void (async () => {
      for (const item of items) {
        try {
          const found = await api.similarLinks(kind, item, lang === "it" ? "it" : "us", stop.signal);
          if (!stop.signal.aborted) setLinks(old => ({ ...old, [similarKey(item)]: found }));
        } catch {
          // The search links stay in place.
        }
        if (stop.signal.aborted) return;
        setChecked(n => n + 1);
      }
    })();
    return () => stop.abort();
  }, [items, kind, lang]);

  function download() {
    if (!items) return;
    // The byte order mark lets Excel read accented names.
    const blob = new Blob(["\uFEFF", similarCsv({ artist, album }, items, links, lang)], { type: "text/csv;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `flacflow-similar-${kind}s.csv`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  }

  return <section className="mt-6 space-y-3" data-testid={`similar-${kind}s`} aria-label={t(`similar.${kind}`)}>
    <h2 className="text-base font-semibold">{t(`similar.${kind}`)}</h2>
    {!items?.length && <>
      <p className="text-xs">{t("similar.privacy")} {usesLastfm && t("similar.privacyLastfm")}</p>
      <Button size="sm" icon={Radio} disabled={search.isPending} onClick={() => search.mutate()}>{t(`similar.find.${kind}`)}</Button>
    </>}
    <div role="status" className="text-sm">
      {search.isPending && t("common.loading")}
      {items && !items.length && t(search.data?.matched ? "similar.none" : "similar.unknown")}
    </div>
    {search.error && <Alert tone="error">{search.error.message}</Alert>}
    {search.data?.lastfm && <Alert tone="warn">{t(`be.lastfm.${search.data.lastfm}`)}</Alert>}
    {!!items?.length && <>
      {search.data?.partial && <Alert tone="warn">
        {t("similar.partial")} <button className="link" disabled={search.isPending} onClick={() => search.mutate()}>{t("common.retry")}</button>
      </Alert>}
      <p className="text-xs">{t(merged ? "similar.sourceMerged" : "similar.source")} {t("similar.searchNote")}</p>
      <ol className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {items.map((item, i) => <li key={similarKey(item)} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-sm">
          <span className="w-5 text-right tabular-nums">{i + 1}</span>
          <span className="min-w-48 flex-1 break-words">
            <span className="font-medium">{item.album || item.artist}</span>
            {item.album && <span className="block text-xs">{item.artist}</span>}
            {item.detail && <span className="block text-xs">{item.detail}</span>}
            {item.basis === "popular" && <span className="block text-xs">{t("similar.popular")}</span>}
            {merged && <span className="block text-xs">{sourceNames(item)}</span>}
          </span>
          <span className="flex flex-wrap gap-x-3 gap-y-1">
            {providers.map(({ id, name }) => {
              const direct = links[similarKey(item)]?.[id];
              const Icon = direct ? ExternalLink : Search;
              const label = t(direct ? "similar.direct" : "similar.search", { name: similarName(item), provider: name });
              return <a key={id} className="link inline-flex items-center gap-1" href={direct ?? searchLink(id, item, lang)}
                target="_blank" rel="noopener noreferrer" aria-label={label} title={label}>
                {name}<Icon size={12} aria-hidden />
              </a>;
            })}
          </span>
        </li>)}
      </ol>
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" icon={Download} onClick={download}>{t("similar.csv")}</Button>
        {checked < items.length && <span className="text-xs tabular-nums">
          {t("similar.linking", { n: checked, total: items.length })}</span>}
      </div>
    </>}
  </section>;
}
