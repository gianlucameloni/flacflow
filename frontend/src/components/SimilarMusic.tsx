import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, ExternalLink, Library, Radio, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { usePersistentState } from "../hooks/usePersistentState";
import { LibraryCover } from "./LibraryNotice";
import { QueryState } from "./ui/QueryState";
import type { SimilarItem, SimilarLinks, SimilarResult } from "../api/types";
import { useLang, useT } from "../i18n";
import { providers, searchLink, similarCsv, similarKey, similarName, sourceNames } from "./similarLinks";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function SimilarMusic({ kind, artist, album, load }: {
  kind: "artist" | "album"; artist: string; album?: string; load: (signal: AbortSignal, lastfm: boolean) => Promise<SimilarResult>;
}) {
  const t = useT();
  const lang = useLang();
  const active = useRef<AbortController | null>(null);
  const restoreFocus = useRef(false);
  const title = useRef<HTMLHeadingElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [preferred, remember] = usePersistentState("flacflow.similar.provider", "qobuz");
  const provider = providers.find(p => p.id === preferred) ?? providers[0]!;
  const [results, setResults] = useState<SimilarResult>();
  const search = useMutation({
    meta: { inline: true },
    mutationFn: ({ signal, lastfm }: { signal: AbortSignal; lastfm: boolean }) => load(signal, lastfm),
    onSuccess: (data, { signal }) => {
      if (!signal.aborted && data.items.length) setResults(data);
    },
    retry: false,
  });
  useEffect(() => () => active.current?.abort(), []);
  const [links, setLinks] = useState<Record<string, SimilarLinks>>({});
  const [checked, setChecked] = useState(0);
  // A retry can fail or be cancelled while the previous list is still useful.
  const items = results?.items;
  const response = search.data ?? results;
  const issues = [
    ["MusicBrainz", response?.musicbrainz],
    ["ListenBrainz", response?.listenbrainz],
    ["Last.fm", response?.lastfm],
  ] as const;
  const failed = !!(response?.partial || response?.lastfm);
  const retrying = search.isPending && !!items;
  const settings = useQuery({ queryKey: ["lastfm"], queryFn: api.lastfm, staleTime: 60_000, retry: false });
  const ready = !!settings.data && !settings.error;
  const usesLastfm = !!settings.data?.suggestions && settings.data.api_key !== "none";
  const local = items?.filter(item => item.local.length) ?? [];
  const external = items?.filter(item => !item.local.length) ?? [];
  const pendingLinks = checked < external.length;

  function start() {
    if (!ready || search.isPending) return;
    active.current = new AbortController();
    search.mutate({ signal: active.current.signal, lastfm: usesLastfm });
  }

  function cancel() {
    active.current?.abort();
    search.reset();
  }

  function close() {
    restoreFocus.current = true;
    setResults(undefined);
    cancel();
  }

  useEffect(() => {
    if (search.isIdle && restoreFocus.current && ready) {
      restoreFocus.current = false;
      trigger.current?.focus();
    } else if (items?.length && !search.isPending) title.current?.focus();
    else if (search.data || search.error) trigger.current?.focus();
  }, [items, search.data, search.error, search.isIdle, search.isPending, ready]);

  // MusicBrainz takes one request per second, so the pages arrive one item at a time.
  useEffect(() => {
    if (!items) return;
    const stop = new AbortController();
    setLinks({});
    setChecked(0);
    void (async () => {
      for (const item of items) {
        if (item.local.length) continue;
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

  function row(item: SimilarItem) {
    const first = item.local.find(a => a.cover) ?? item.local[0];
    const direct = links[similarKey(item)]?.[provider.id];
    const Icon = direct ? ExternalLink : Search;
    const label = t(direct ? "similar.direct" : "similar.search", { name: similarName(item), provider: provider.name });
    const albumLink = (copy: SimilarItem["local"][number], text: string) =>
      <Link key={copy.id} className="link inline-flex min-h-11 min-w-0 items-center text-sm" to="/library/album/$albumId"
        params={{ albumId: String(copy.id) }}>{text}</Link>;
    const source = item.album && item.sources.length > 1 ? t("similar.artistVote") : sourceNames(item);
    return <li key={similarKey(item)} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3 text-sm">
      <div className="flex min-w-0 flex-auto items-center gap-3 basis-64">
        <span className="w-11 shrink-0">
          <LibraryCover album={{ id: first?.id ?? 0, available: !!first, cover: !!first?.cover }} />
        </span>
        <div className="min-w-0 [overflow-wrap:anywhere]">
          <p className="font-semibold">{item.album || item.artist}</p>
          {item.album && <p>{item.artist}</p>}
          {item.detail && <p className="text-xs">{item.detail}</p>}
          {first && <p className="text-xs">{item.album
            ? [first.edition, ...first.formats].filter(Boolean).join(" · ")
            : t("count.album", { n: new Set(item.local.map(a => a.title)).size })}</p>}
          <p className="text-xs text-zinc-600 dark:text-zinc-300">
            {item.basis === "popular" && <>{t("similar.popular")} · </>}{source}
          </p>
        </div>
      </div>
      {!first ? <a className="link inline-flex min-h-11 items-center gap-2" aria-label={label} title={label}
        target="_blank" rel="noopener noreferrer" href={direct ?? searchLink(provider.id, item, lang)}>
        {t(direct ? "similar.openOn" : "similar.searchOn", { provider: provider.name })}<Icon size={16} aria-hidden />
      </a> : item.local.length === 1 ? albumLink(first, t("similar.open")) :
        <details className="min-w-0 [overflow-wrap:anywhere] open:w-full">
          <summary className="min-h-11 py-2 font-medium">{t(item.album ? "similar.copies" : "similar.albums", { n: item.local.length })}</summary>
          <div className="grid">{item.local.map(copy => albumLink(copy,
            [copy.title, copy.edition, ...copy.formats, "#" + copy.id].filter(Boolean).join(" · ")))}</div>
        </details>}
    </li>;
  }

  return <section className="my-3 min-w-0 space-y-3 [overflow-wrap:anywhere]" data-testid={`similar-${kind}s`}
    aria-label={t(`similar.${kind}`)} onKeyDown={e => {
      if (e.key === "Escape" && (search.isPending || items?.length)) {
        e.stopPropagation();
        if (retrying) cancel();
        else close();
      }
    }}>
    {!items?.length && <>
      {!ready ? <QueryState of={[settings]} /> : <div className="flex flex-wrap items-center gap-3">
        <Button ref={trigger} icon={Radio} disabled={search.isPending} onClick={start}>{t(`similar.find.${kind}`)}</Button>
        <p className="min-w-0 flex-1 basis-64 text-xs text-zinc-600 dark:text-zinc-300">
          {t("similar.privacy")} {usesLastfm && t("similar.privacyLastfm")}
        </p>
      </div>}
      {settings.data?.suggestions_review && <p className="text-xs">{t("similar.review")}</p>}
    </>}
    <div role="status" className="flex flex-wrap items-center gap-2 text-sm empty:hidden">
      {search.isPending && <>{t(usesLastfm ? "similar.comparing" : "similar.loading")}
        <Button size="sm" onClick={retrying ? cancel : close}>{t("common.cancel")}</Button></>}
      {search.data && !search.data.items.length && (items || !failed) &&
        t(items ? "similar.previous" : search.data.matched ? "similar.none" : "similar.unknown")}
    </div>
    {search.error && <Alert tone="error">{search.error.message}</Alert>}
    {!search.isPending && issues.map(([provider, problem]) => problem &&
      <Alert key={provider} tone="warn">{problem === "suggestion_key" || problem === "pro_required"
        ? t(`be.lastfm.${problem}`) : t(`similar.${problem}`, { provider })}</Alert>)}
    {response?.partial && !response.musicbrainz && !response.listenbrainz && <Alert tone="warn">{t("similar.partial")}</Alert>}
    {!!items?.length && <div className="card space-y-4 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 tabIndex={-1} ref={title} className="mr-auto min-w-0 text-base font-semibold">
          {t(`similar.${kind}`)} · {album || artist}
        </h2>
        <Button size="sm" icon={Download} onClick={download}>{t("similar.csv")}</Button>
        <Button iconOnly size="sm" icon={X} label={t("common.close")} onClick={close} />
      </div>
      {!search.isPending && (failed || search.error || !search.data?.items.length) && (ready
        ? <div className="flex flex-wrap items-center gap-2 text-xs">
          <Button size="sm" onClick={start}>{t("common.retry")}</Button>
          {t("similar.privacy")} {usesLastfm && t("similar.privacyLastfm")}
        </div> : <QueryState of={[settings]} />)}
      {!!local.length && <section>
        <h3 className="flex items-center gap-2 font-semibold"><Library size={18} aria-hidden />{t("similar.local")} · {local.length}</h3>
        <ol className="divide-y divide-zinc-200 dark:divide-zinc-800">{local.map(row)}</ol>
      </section>}
      {!!external.length && <section>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">{t("similar.external")} · {external.length}</h3>
          <label className="flex min-w-0 flex-wrap items-center gap-2 text-sm">{t("similar.service")}
            <select className="select max-w-full !w-auto" value={provider.id} onChange={e => remember(e.target.value)}>
              {providers.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
        </div>
        <p role="status" className="mt-2 text-xs">{pendingLinks &&
          <>{t("similar.linking", { n: checked, total: external.length })} · {t("similar.csvPending")}</>}</p>
        <ol className="divide-y divide-zinc-200 dark:divide-zinc-800">{external.map(row)}</ol>
      </section>}
    </div>}
  </section>;
}
