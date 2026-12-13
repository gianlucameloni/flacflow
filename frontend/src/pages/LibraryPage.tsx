import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderPlus, Library, RefreshCw, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { LibraryAlbum, LibraryFolder } from "../api/types";
import { ExportFolderPicker } from "../components/ExportFolderPicker";
import { LibraryCover, LibraryDetail } from "../components/LibraryNotice";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { PageHeader } from "../components/ui/PageHeader";
import { fmtDateTime, useT } from "../i18n";

const LIMIT = 36;
const muted = "text-sm text-zinc-500 dark:text-zinc-400";

export function LibraryPage() {
  const t = useT();
  const qc = useQueryClient();
  const [picker, setPicker] = useState(false);
  const [remove, setRemove] = useState<LibraryFolder>();
  const [album, setAlbum] = useState<LibraryAlbum>();
  const [folder, setFolder] = useState("");
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const timer = setTimeout(() => { setSearch(text.trim()); setOffset(0); }, 250);
    return () => clearTimeout(timer);
  }, [text]);
  const folders = useQuery({ queryKey: ["library", "folders"], queryFn: api.libraryFolders });
  const roots = folders.data ?? [];
  const scan = useQuery({
    queryKey: ["library", "scan"], queryFn: api.libraryScan,
    refetchInterval: (q) => q.state.data?.status === "running" ? 1200 : false,
  });
  const state = scan.data;
  const running = state?.status === "running";
  const wasRunning = useRef(false);
  useEffect(() => {
    // A reconnect may have missed the completion event while polling continued.
    if (wasRunning.current && !running) {
      void qc.invalidateQueries({ queryKey: ["library", "folders"] });
      void qc.invalidateQueries({ queryKey: ["library", "albums"] });
      void qc.invalidateQueries({ queryKey: ["albums", "library"] });
    }
    wasRunning.current = running;
  }, [running, qc]);
  const active = roots.some((r) => String(r.id) === folder) ? folder : "";
  const results = useQuery({
    queryKey: ["library", "albums", search, active, offset],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ q: search, offset: String(offset), limit: String(LIMIT) });
      if (active) params.set("folder_id", active);
      return api.libraryAlbums(params, signal);
    },
    enabled: roots.length > 0,
  });
  const total = results.data?.total;
  useEffect(() => {
    if (total !== undefined && offset > 0 && offset >= total) setOffset(0);
  }, [total, offset]);
  const change = useMutation({
    meta: { inline: true },
    mutationFn: async (run: () => Promise<unknown>) => { await run(); },
    onSuccess: async () => {
      setRemove(undefined);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["library"] }),
        qc.invalidateQueries({ queryKey: ["albums", "library"] }),
      ]);
    },
  });
  const busy = change.isPending || running;
  const error = change.error ?? folders.error ?? scan.error ?? results.error;
  const add = <Button icon={FolderPlus} disabled={busy} variant="primary" data-testid="library-add"
    onClick={() => setPicker(true)}>{t("library.add")}</Button>;
  return <div className="space-y-5">
    <PageHeader title={t("nav.library")} subtitle={t("library.intro")} actions={roots.length > 0 && add} />
    {error && !remove && <Alert tone="error">{error.message}</Alert>}
    {folders.isPending && <p role="status">{t("common.loading")}</p>}
    {state && running && <Alert data-testid="library-scanning">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="break-all">{t("library.progress", { path: state.path ?? "", n: state.files })}</span>
        <Button size="sm" disabled={change.isPending} onClick={() => change.mutate(api.libraryCancel)}>{t("common.stop")}</Button>
      </div>
    </Alert>}
    {state && state.status === "error" && state.error && <Alert tone="error">{t.msg(state.error)}</Alert>}
    {state?.status === "cancelled" && <Alert>{t("library.cancelled")}</Alert>}
    {state?.status === "done" && state.skipped > 0 && <Alert tone="warn">{t("library.skipped", { n: state.skipped, path: state.path ?? "" })}</Alert>}
    {!roots.length && folders.isSuccess && !running && <div className="card flex flex-col items-center gap-3 p-10 text-center">
      <Library size={36} aria-hidden className="text-indigo-500" />
      <h2 className="text-lg font-semibold">{t("library.start")}</h2>
      <p className={`max-w-xl ${muted}`}>{t("library.help")}</p>
      {add}
    </div>}
    {roots.length > 0 && <>
      <details className="card px-4 py-3" data-testid="library-roots">
        <summary className="cursor-pointer text-sm font-medium">
          {t("library.roots", { n: roots.length })} · {t("count.album", { n: roots.reduce((n, r) => n + r.albums, 0) })} · {t("count.track", { n: roots.reduce((n, r) => n + r.tracks, 0) })}
          {roots.some((r) => !r.available) && <span className="ml-2"><Badge tone="warn">{t("library.offline")}</Badge></span>}
        </summary>
        <p className={`my-2 ${muted}`}>{t("library.refreshHelp")}</p>
        <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
          {roots.map((r) => <li key={r.id} className="flex flex-wrap items-center gap-3 py-2">
            <div className="min-w-0 flex-1 text-sm">
              <div className="break-all font-medium">{r.path}</div>
              <span className={muted}>{t(r.kind === "reference" ? "library.reference" : "library.export")} · {t("count.album", { n: r.albums })} · {r.scanned_at ? fmtDateTime(r.scanned_at) : t("library.unscanned")}</span>
              {!r.available && <Badge tone="warn">{t("library.offline")}</Badge>}
            </div>
            <Button size="sm" icon={RefreshCw} disabled={busy} onClick={() => change.mutate(() => api.libraryRefresh(r.id))}>{t("library.refresh")}</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => { change.reset(); setRemove(r); }}>{t("library.forget")}</Button>
          </li>)}
        </ul>
      </details>
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative min-w-56 flex-1">
          <Search size={16} aria-hidden className="absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />
          <input type="search" className="input w-full !pl-9" data-testid="library-search" value={text} maxLength={200}
            aria-label={t("library.search")} placeholder={t("library.search")} onChange={(e) => setText(e.target.value)} />
        </label>
        {roots.length > 1 && <select className="select max-w-full sm:max-w-xs" value={active} aria-label={t("library.all")}
          onChange={(e) => { setFolder(e.target.value); setOffset(0); }}>
          <option value="">{t("library.all")}</option>
          {roots.map((r) => <option key={r.id} value={r.id}>{r.path}</option>)}
        </select>}
        {total !== undefined && total > 0 && <span className={muted}>{offset + 1}–{Math.min(offset + LIMIT, total)} / {total}</span>}
      </div>
      {results.isPending && <div role="status">{t("common.loading")}</div>}
      {total === 0 && !running && <p role="status" className={muted}>{t(search ? "library.noResults" : "library.empty")}</p>}
      <div className="grid gap-5 [grid-template-columns:repeat(auto-fill,minmax(min(100%,11rem),1fr))]">
        {results.data?.items.map((a) => <button key={a.id} type="button" data-testid="library-album" onClick={() => setAlbum(a)}
          className="group flex min-w-0 flex-col gap-1 rounded-lg text-left text-sm focus-visible:outline-2 focus-visible:outline-indigo-500" title={a.folder}>
          <LibraryCover album={a} />
          <strong className="mt-1 line-clamp-2 w-full break-words group-hover:underline">{a.title}</strong>
          <span className="w-full truncate">{a.artist}</span>
          {(a.edition || a.provider) && <span className={`line-clamp-2 w-full break-words ${muted}`}>{[a.edition, a.provider].filter(Boolean).join(" · ")}</span>}
          <span className={`line-clamp-2 w-full break-words ${muted}`}>{a.formats.join(" · ")}</span>
          {!a.available && <Badge tone="warn">{t("library.offline")}</Badge>}
        </button>)}
      </div>
      {total !== undefined && total > LIMIT && <div className="flex justify-center gap-2">
        <Button disabled={!offset} onClick={() => { setOffset(offset - LIMIT); window.scrollTo(0, 0); }}>{t("tools.previousPage")}</Button>
        <Button disabled={offset + LIMIT >= total} onClick={() => { setOffset(offset + LIMIT); window.scrollTo(0, 0); }}>{t("tools.nextPage")}</Button>
      </div>}
    </>}
    {album && <LibraryDetail album={album} close={() => setAlbum(undefined)} />}
    <ExportFolderPicker open={picker} initial="" kind="check" title={t("library.add")} onCancel={() => setPicker(false)}
      onPick={(path) => { setPicker(false); setText(""); setFolder(""); setOffset(0); change.mutate(() => api.libraryAdd(path)); }} />
    {remove && <Dialog open destructive busy={change.isPending} title={t("library.forget")} onClose={() => setRemove(undefined)}
      footer={<><Button disabled={change.isPending} onClick={() => setRemove(undefined)}>{t("common.cancel")}</Button>
        <Button variant="danger" disabled={busy} onClick={() => change.mutate(() => api.libraryRemove(remove.id))}>{t("library.forget")}</Button></>}>
      <p className="break-all">{t("library.confirm", { path: remove.path })}</p>
      {change.error && <Alert tone="error">{change.error.message}</Alert>}
    </Dialog>}
  </div>;
}
