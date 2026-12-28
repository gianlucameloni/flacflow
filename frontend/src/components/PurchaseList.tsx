import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Archive, Folder, Info, RefreshCw, Search, Undo2, X } from "lucide-react";
import { newRequestId } from "../api/preview";
import { PurchaseDetails } from "./PurchaseDetails";
import { PurchaseReviewProgress } from "./PurchaseReviewProgress";
import { api, ApiError } from "../api/client";
import type { PurchaseItem, PurchaseState, PurchasesView } from "../api/types";
import { fmtDateTime, fmtSize } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { Dialog } from "./ui/Dialog";
import { Tabs, TabPanel } from "./ui/Tabs";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { labelMap, useT } from "../i18n";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const AUTO_LABEL = labelMap<NonNullable<PurchaseItem["auto"]>["status"]>("purchaseAuto");

export function usePurchases() {
  return useQuery({ queryKey: ["purchases"], queryFn: api.purchases, refetchInterval: 60_000 });
}

/** Outcome of the automatic mode (DESIGN 14.11), with the reason when it stopped. */
function AutoLine({ auto }: { auto: NonNullable<PurchaseItem["auto"]> }) {
  const t = useT();
  const tone = auto.status === "needs_attention" ? "warn" : auto.status === "done" ? "ok" : "info";
  return (
    <div className="flex basis-full flex-wrap items-start gap-x-2 gap-y-0.5 pl-6 text-xs" data-testid="purchase-auto">
      <Badge tone={tone}>{AUTO_LABEL[auto.status]}</Badge>
      {auto.provider && <span className="text-zinc-500 dark:text-zinc-400">{auto.provider}</span>}
      {auto.reason && <span className="min-w-0 flex-1 text-zinc-700 dark:text-zinc-300">{t.msg(auto.reason)}</span>}
    </div>
  );
}

type InboxTab = "inbox" | "deferred" | "processed" | "ignored";
interface Notice {
  text: string;
  token?: string | null;
  error?: boolean;
  retry?: boolean;
}

export function PurchaseList({ onClose, onOpened, workspaceOpen }: {
  onClose: () => void;
  onOpened: () => void;
  workspaceOpen: boolean;
}) {
  const t = useT();
  const qc = useQueryClient();
  const q = usePurchases();
  const data = q.data;
  const [tab, setTab] = useState<InboxTab>("inbox");
  const [query, setQuery] = useState("");
  const [selection, setSelection] = useState(new Set<string>());
  const [review, setReview] = useState<Awaited<ReturnType<typeof api.reviewPurchases>>>();
  const [details, setDetails] = useState<string>();
  const [confirm, setConfirm] = useState<PurchaseItem[]>();
  const [notice, setNotice] = useState<Notice>();
  const clear = () => setSelection(new Set());
  const update = (view: PurchasesView) => {
    qc.setQueryData(["purchases"], view);
    void qc.invalidateQueries({ queryKey: ["source-catalog"] });
  };
  const onError = (error: Error) => setNotice({ text: errMsg(error), error: true });
  const reviewError = (error: Error, retry = false) => {
    const stopped = error instanceof ApiError && error.code === "purchases.stopped";
    setNotice({ text: errMsg(error), error: !stopped, retry: retry && !stopped });
  };
  const check = useMutation({
    mutationKey: ["purchase-check"],
    mutationFn: api.checkPurchases,
    onSuccess: (v) => {
      update(v);
      setNotice({ text: v.found ? (v.found === 1 ? t("common.found1New") : t("common.foundNNew", { n: v.found })) : v.count > 0 ? t("common.noOtherNew") : t("common.noNewPurchases") });
    },
    onError,
  });
  const find = useMutation({
    mutationFn: api.reviewPurchases,
    onSuccess: result => {
      update(result);
      setReview(result);
      setQuery("");
      setSelection(new Set(result.items.filter(i => result.matches[i.path] === "full").map(i => i.path)));
      setNotice(undefined);
    },
    onError: error => reviewError(error, true),
  });
  const change = useMutation({
    mutationFn: ({ paths, state, rows, id }: { paths: string[]; state: PurchaseState; rows?: PurchaseItem[]; id?: string }) =>
      api.changePurchases(paths, state, rows && Object.fromEntries(rows.map(i => [i.path, i.signature!])),
        rows?.filter(i => review?.matches[i.path] === "full").map(i => i.path), id),
    onSuccess: ({ updated, undo_token, ...view }, { paths }) => {
      update(view);
      clear();
      setReview(undefined);
      setConfirm(undefined);
      const partial = updated !== paths.length;
      setNotice({
        text: partial ? t("purchases.partial", { n: updated, total: paths.length }) : t("purchases.changed", { n: updated }),
        token: undo_token, error: partial,
      });
    },
    onError: error => { setConfirm(undefined); reviewError(error); },
  });
  const undo = useMutation({
    mutationFn: api.undoPurchases,
    onSuccess: (view) => {
      update(view);
      clear();
      setNotice({ text: t("purchases.undone") });
    },
    onError,
  });
  const open = useMutation({
    mutationFn: (path: string) => api.openWorkspace(path),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      onOpened();
    },
    onError,
  });
  const busy = find.isPending || check.isPending || change.isPending || undo.isPending || open.isPending;
  const progressId = find.isPending ? find.variables : change.isPending ? change.variables.id : undefined;
  const groups = {
    inbox: review?.items ?? data?.items ?? [],
    processed: data?.held?.filter(it => it.state === "processed") ?? [],
    deferred: data?.held?.filter(it => it.state === "deferred") ?? [],
    ignored: data?.held?.filter(it => it.state === "ignored") ?? [],
  };
  const rows = groups[tab];
  const needle = query.trim().toLocaleLowerCase();
  const visible = rows.filter(it => it.path.toLocaleLowerCase().includes(needle) || it.name.toLocaleLowerCase().includes(needle));
  const picked = visible.filter(it => selection.has(it.path)).map(it => it.path);
  const all = picked.length > 0 && picked.length === visible.length;
  const toggle = (path: string) => {
    const next = new Set(selection);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    setSelection(next);
  };
  const restore = (paths: string[]) => change.mutate({ paths, state: "inbox" });
  const ignore = (paths: string[]) => change.mutate({ paths, state: "ignored" });
  const tabs = (["inbox", "deferred", "processed", "ignored"] as const).map(value => ({
    value,
    label: <>
      {value === "inbox" ? t("common.newPurchases") : value === "processed" ? t("purchases.processed") : t(value === "deferred" ? "purchases.deferredTab" : "purchases.ignoredTab")}
      <Badge tone={value === tab ? "accent" : "neutral"}>{groups[value].length}</Badge>
    </>,
  }));
  return (
    <Dialog open size="xl" testId="purchases-panel" busy={busy} onClose={onClose}
      className="h-[min(82vh,48rem)] [&_[data-dialog-body]]:flex [&_[data-dialog-body]]:flex-col"
      title={
        <span className="flex items-center gap-2">
          <span className="mr-auto">{t("purchases.title")}</span>
          <Button size="sm" icon={RefreshCw} disabled={busy || !!review} onClick={() => check.mutate()} data-testid="purchases-check">
            {check.isPending ? t("common.checking") : t("common.checkNow")}
          </Button>
          <Button variant="ghost" icon={X} iconOnly label={t("common.close")} disabled={busy} onClick={onClose} />
        </span>
      }
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400">
          {notice ? (
            <div role={notice.error ? "alert" : "status"} className="flex flex-wrap items-center gap-2">
              <span className={notice.error ? "text-red-600 dark:text-red-300" : "text-zinc-800 dark:text-zinc-100"}>{notice.text}</span>
              {notice.retry && tab === "inbox" && <Button size="sm" disabled={busy}
                onClick={() => find.mutate(newRequestId())}>{t("common.retry")}</Button>}
              {notice.token && <Button size="sm" icon={Undo2} disabled={busy} data-testid="purchases-undo"
                onClick={() => undo.mutate(notice.token!)}>{t("workspace.undo")}</Button>}
            </div>
          ) : data?.last_check && (
            <span>
              {t("common.lastCheck", { when: fmtDateTime(data.last_check) })}
              {data.interval_min > 0 && <> · <Link to="/settings" search={{ tab: "automation", section: "purchases" }}
                className="link" data-testid="purchases-interval-link" onClick={onClose}>
                {t("common.everyMin", { n: data.interval_min })}
              </Link></>}
            </span>
          )}
          <span className="ml-auto tabular-nums">{t("purchases.results", { n: visible.length, total: rows.length })}</span>
        </div>
      }>
      <Tabs idPrefix="purchases" value={tab} items={tabs} label={t("purchases.title")}
        className="shrink-0 max-sm:[&>button]:flex-1 max-sm:[&>button]:flex-col max-sm:[&>button]:justify-between max-sm:[&>button]:px-1 max-sm:[&>button]:text-xs"
        onChange={value => { setTab(value); setQuery(""); setReview(undefined); clear(); }} />
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <label className="relative min-w-44 flex-1">
          <Search size={16} aria-hidden className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 dark:text-zinc-400" />
          <input type="search" className="input w-full pl-9" data-testid="purchases-search"
            aria-label={t("purchases.search")} placeholder={t("purchases.search")} value={query}
            onChange={e => { setQuery(e.target.value); clear(); }} />
        </label>
        {tab === "inbox" && !review && <Button size="sm" disabled={busy || !rows.length}
          data-testid="purchases-find" onClick={() => find.mutate(newRequestId())}>
          {find.isPending ? t("common.checking") : t("purchases.find")}
        </Button>}
        {picked.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="purchases-selection">
            <span className="font-medium tabular-nums">{t("purchases.selected", { n: picked.length })}</span>
            <Button icon={X} iconOnly label={t("library.clearSelection")} size="sm" variant="ghost" onClick={clear} />
            {tab === "inbox" && <Button size="sm" data-testid="purchases-mark"
              disabled={busy || visible.some(i => selection.has(i.path) && !i.signature)}
              onClick={() => setConfirm(visible.filter(i => selection.has(i.path)))}>{t("purchases.mark")}</Button>}
            {tab === "inbox" && !review && <Button size="sm" disabled={busy} onClick={() => change.mutate({ paths: picked, state: "deferred" })}>{t("purchases.defer")}</Button>}
            {tab !== "ignored" && tab !== "processed" && !review && <Button size="sm" disabled={busy} onClick={() => ignore(picked)}>{t("common.ignore")}</Button>}
            {tab !== "inbox" && <Button size="sm" variant="primary" data-testid="purchases-restore" disabled={busy} onClick={() => restore(picked)}>{t("purchases.restoreN", { n: picked.length })}</Button>}
          </div>
        )}
      </div>
      {review && <div className="flex flex-wrap items-center gap-2 text-sm" role="status">
        <span>{t("purchases.summary", {
          full: Object.values(review.matches).filter(m => m === "full").length,
          partial: Object.values(review.matches).filter(m => m === "partial").length,
          none: Object.values(review.matches).filter(m => m === "none").length,
        })}</span>
        <Button size="sm" onClick={() => { setReview(undefined); clear(); }} disabled={busy}>{t("common.cancel")}</Button>
      </div>}
      {details && <PurchaseDetails path={details} issues={review?.issues?.[details]} match={review?.matches[details]}
        onClose={() => setDetails(undefined)} />}
      {progressId && <PurchaseReviewProgress key={progressId} id={progressId} confirming={change.isPending} />}
      {confirm && !progressId && <ConfirmDialog open busy={busy} title={t("purchases.confirm", { n: confirm.length })}
        message={<><p>{t("purchases.confirmHelp")}</p>
          <ul className="mt-2 max-h-52 overflow-auto">{confirm.map(i => <li className="wrap-anywhere" key={i.path}>{i.path}</li>)}</ul></>}
        confirmLabel={t("purchases.mark")} onCancel={() => setConfirm(undefined)}
        onConfirm={() => change.mutate({ paths: confirm.map(i => i.path), state: "processed", rows: confirm, id: newRequestId() })} />}
      {workspaceOpen && (tab === "inbox" || tab === "processed") && rows.length > 0 && (
        <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="purchases-ws-open">{t("purchases.closeWorkspaceFirst")}</p>
      )}
      {(data?.error || q.error) && <p role="alert" className="text-sm text-red-600 dark:text-red-300">{data?.error ? t.msg(data.error) : errMsg(q.error)}</p>}
      <TabPanel idPrefix="purchases" value={tab} active key={tab + query}
        className="min-h-24 flex-1 overflow-auto rounded-control border border-zinc-200 dark:border-zinc-700">
        <div className="sticky top-0 z-10 flex items-center gap-3 border-b border-zinc-200 bg-zinc-50 px-3 py-2 text-xs font-medium uppercase text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
          <input type="checkbox" checked={all} disabled={!visible.length || busy} data-testid="purchases-select-all"
            aria-label={t("shortcuts.selectAll")} ref={el => { if (el) el.indeterminate = picked.length > 0 && !all; }}
            onChange={() => setSelection(all ? new Set() : new Set(visible.map(it => it.path)))} />
          <span className="flex-1 sm:pl-7">{t("purchases.purchase")}</span>
          <span className="hidden w-36 text-center md:block">{t("purchases.status")}</span>
          <span className="hidden w-48 text-center md:block">{t("workspace.actions")}</span>
        </div>
        {!visible.length && <p className="p-6 text-center text-sm text-zinc-500 dark:text-zinc-400">
          {q.isLoading ? t("common.loading") : needle ? t("compare.noResults") : tab === "inbox"
            ? t("common.noNewPurchases") + "." + (data?.interval_min === 0 ? t("common.automaticCheckingIs") : "")
            : tab === "processed" ? t("purchases.noProcessed") : t(tab === "deferred" ? "purchases.noDeferred" : "purchases.noIgnored")}
        </p>}
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {visible.map(it => (
            <li key={it.path} data-testid="purchase-item"
              className={`flex flex-wrap items-center gap-3 px-3 py-2 [content-visibility:auto] [contain-intrinsic-size:auto_68px] ${selection.has(it.path) ? "bg-indigo-50 dark:bg-indigo-950/60" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/50"}`}>
              <label className="flex min-w-0 basis-full cursor-pointer items-center gap-3 md:flex-1">
                <input type="checkbox" aria-label={it.path} checked={selection.has(it.path)} disabled={busy} onChange={() => toggle(it.path)} />
                {it.kind === "zip" ? <Archive size={16} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" /> : <Folder size={16} aria-hidden className="shrink-0 text-zinc-500 dark:text-zinc-400" />}
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium" title={it.path}>{it.name}
                    {it.updated && tab === "inbox" && <> · {t("purchases.updated")}</>}
                  </span>
                  <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400" title={it.path}>
                    {it.path !== it.name && <>{it.path.slice(0, it.path.lastIndexOf("/"))} · </>}
                    {t("tools.audioFilesN", { n: it.flac_count })} · {fmtSize(it.size)} · {it.processed_at
                      ? t("purchases.processedAt", { when: fmtDateTime(it.processed_at) })
                      : t("common.foundAt", { when: fmtDateTime(it.found_at) })}
                  </span>
                </span>
              </label>
              <div className="flex items-center justify-center md:w-36">
                {review ? <Badge>{t(review.matches[it.path] === "full" ? "purchases.full"
                  : review.matches[it.path] === "partial" ? "purchases.some" : "purchases.none")}</Badge>
                : tab === "processed" ? <Badge tone="ok">{t("purchases.processed")}</Badge> : tab === "inbox" ? (
                  <select className="select max-w-36 py-1 text-xs" value={it.state ?? "inbox"} disabled={busy} aria-label={t("purchases.status") + " · " + it.name}
                    onChange={e => change.mutate({ paths: [it.path], state: e.target.value as PurchaseState })}>
                    <option value="inbox">{t("purchases.inbox")}</option>
                    <option value="attention">{t("purchases.attention")}</option>
                    <option value="deferred">{t("purchases.deferred")}</option>
                  </select>
                ) : <Badge>{t(tab === "ignored" ? "purchases.ignored" : "purchases.deferred")}</Badge>}
              </div>
              <div className="ml-auto flex flex-wrap items-center justify-end gap-1 md:w-48 md:justify-center">
                {tab === "inbox" && <Button icon={Info} iconOnly size="sm" variant="ghost" disabled={busy}
                  label={t("purchases.why") + " · " + it.name} onClick={() => setDetails(it.path)} />}
                {tab !== "ignored" && tab !== "processed" && !review && <Button size="sm" variant="ghost" disabled={busy} onClick={() => ignore([it.path])}>{t("common.ignore")}</Button>}
                {(tab === "inbox" || tab === "processed") && !review && <Button size="sm" variant="primary" disabled={busy || workspaceOpen} title={workspaceOpen ? t("purchases.closeWorkspaceFirst") : undefined}
                      onClick={() => open.mutate(it.path)} data-testid="purchase-open">{t("purchases.open")}</Button>}
                {tab !== "inbox" && <Button size="sm" disabled={busy} onClick={() => restore([it.path])}>{t("purchases.restore")}</Button>}
              </div>
              {it.reason && !it.auto && <span className="basis-full pl-6 text-xs">{t.msg(it.reason)}</span>}
              {it.auto && <AutoLine auto={it.auto} />}
            </li>
          ))}
        </ul>
      </TabPanel>
    </Dialog>
  );
}
