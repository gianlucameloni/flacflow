import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PurchaseQueue } from "./PurchaseQueue";
import { Link } from "@tanstack/react-router";
import { Archive, Folder, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import type { PurchaseItem, PurchaseState } from "../api/types";
import { fmtDateTime, fmtSize } from "../lib";
import { toast } from "./Toast";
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
    <div className="flex flex-wrap items-start gap-x-2 gap-y-0.5 pl-6 text-xs" data-testid="purchase-auto">
      <Badge tone={tone}>{AUTO_LABEL[auto.status]}</Badge>
      {auto.provider && <span className="text-zinc-500 dark:text-zinc-400">{auto.provider}</span>}
      {auto.reason && <span className="min-w-0 flex-1 text-zinc-700 dark:text-zinc-300">{t.msg(auto.reason)}</span>}
    </div>
  );
}

/**
 * «Nuovi acquisti»: the purchases found in the source (DESIGN 13.6) with «Apri» on each. It is the first thing the
 * empty Workspace shows, and the header bell opens it in a popover (with «Apri» disabled while a workspace is open).
 */
export function PurchaseList({ onOpened, workspaceOpen = false, className = "card" }: { onOpened?: () => void; workspaceOpen?: boolean; className?: string }) {
  const t = useT();
  const qc = useQueryClient();
  const q = usePurchases();
  const data = q.data;
  const set = (v: typeof data) => qc.setQueryData(["purchases"], v);
  const [selected, setSelected] = useState<string[]>([]);
  const add = useMutation({ mutationFn: (paths: string[]) => api.purchaseQueue(paths, "add"), onSuccess: v => {
    set(v);
    setSelected([]);
  }, onError: e => toast(errMsg(e), "error") });
  const selectable = selected.filter(path => data?.items.some(it => it.path === path) && !data.queue?.includes(path));
  const check = useMutation({
    mutationFn: api.checkPurchases,
    onSuccess: (v) => {
      set(v);
      toast(v.found ? (v.found === 1 ? t("common.found1New") : t("common.foundNNew", { n: v.found })) : v.count > 0 ? t("common.noOtherNew") : t("common.noNewPurchases"));
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const ignore = useMutation({ mutationFn: (paths: string[] | null) => api.ignorePurchases(paths), onSuccess: set, onError: (e) => toast(errMsg(e), "error") });
  const change = useMutation({ mutationFn: ({ path, state }: { path: string; state: PurchaseState }) => api.purchaseState([path], state), onSuccess: set, onError: (e) => toast(errMsg(e), "error") });
  const open = useMutation({
    mutationFn: (path: string) => api.openWorkspace(path),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      onOpened?.();
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const count = data?.count ?? 0;
  return (
    <section className={className} data-testid="purchases-panel" aria-label={t("common.newPurchases")}>
      <div className="flex items-center gap-2 border-b border-zinc-200 px-4 py-2 dark:border-zinc-800">
        <h2 className="text-sm font-semibold">{t("common.newPurchases")}</h2>
        {count > 0 && <Badge tone="accent">{count}</Badge>}
        <div className="ml-auto flex gap-1">
          <Button size="sm" icon={RefreshCw} disabled={check.isPending} onClick={() => check.mutate()} data-testid="purchases-check">
            {check.isPending ? t("common.checking") : t("common.checkNow")}
          </Button>
          <Button size="sm" disabled={count === 0 || ignore.isPending} onClick={() => ignore.mutate(null)} data-testid="purchases-ignore-all">
            {t("common.ignoreAll")}
          </Button>
        </div>
      </div>
      {workspaceOpen && count > 0 && (
        <p className="border-b border-zinc-200 bg-zinc-50 px-4 py-2 text-xs text-zinc-600 dark:border-zinc-800 dark:bg-zinc-800/40 dark:text-zinc-400" data-testid="purchases-ws-open">
          {t("purchases.closeWorkspaceFirst")}
        </p>
      )}
      {count === 0 ? (
        <p className="px-4 py-4 text-sm text-zinc-500 dark:text-zinc-400">
          {t("common.noNewPurchases")}.{data && data.interval_min === 0 && t("common.automaticCheckingIs")}
        </p>
      ) : (
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {data?.items.map((it) => (
            <li key={it.path} className="space-y-1 px-4 py-2" data-testid="purchase-item">
              <div className="flex items-start gap-2">
                <input type="checkbox" aria-label={t("purchases.selectQueued", { path: it.path })}
                  checked={selected.includes(it.path) || (data?.queue?.includes(it.path) ?? false)}
                  disabled={add.isPending || data?.queue?.includes(it.path)}
                  onChange={e => setSelected(e.target.checked ? [...selected, it.path] : selected.filter(p => p !== it.path))} />
                {it.kind === "zip" ? <Archive size={16} aria-hidden className="mt-0.5 shrink-0 text-zinc-500 dark:text-zinc-400" /> : <Folder size={16} aria-hidden className="mt-0.5 shrink-0 text-zinc-500 dark:text-zinc-400" />}
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium" title={it.path}>
                    {it.name}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                    <Badge tone={it.kind === "zip" ? "info" : "neutral"}>{it.kind === "zip" ? "ZIP" : t("common.folder")}</Badge>
                    <span>{t("tools.audioFilesN", { n: it.flac_count })}</span>
                    <span>{fmtSize(it.size)}</span>
                    <span title={it.found_at}>{t("common.foundAt", { when: fmtDateTime(it.found_at) })}</span>
                  </div>
                </div>
                <div className="flex shrink-0 gap-1">
                  <Button size="sm" onClick={() => ignore.mutate([it.path])} disabled={ignore.isPending}>
                    {t("common.ignore")}
                  </Button>
                  <Button size="sm" variant="primary" disabled={open.isPending || workspaceOpen} title={workspaceOpen ? t("purchases.closeWorkspaceFirst") : undefined} onClick={() => open.mutate(it.path)} data-testid="purchase-open">
                    {t("purchases.open")}
                  </Button>
                </div>
              </div>
              <div className="flex items-center gap-2 pl-6 text-xs">
                <label>{t("purchases.status")} <select value={it.state ?? "inbox"} disabled={change.isPending}
                  onChange={e => change.mutate({ path: it.path, state: e.target.value as PurchaseState })}>
                  <option value="inbox">{t("purchases.inbox")}</option>
                  <option value="attention">{t("purchases.attention")}</option>
                  <option value="deferred">{t("purchases.deferred")}</option>
                </select></label>
                {it.reason && !it.auto && <span>{t.msg(it.reason)}</span>}
              </div>
              {it.auto && <AutoLine auto={it.auto} />}
            </li>
          ))}
        </ul>
      )}
      {selectable.length > 0 && <Button size="sm" className="mx-4 my-2" disabled={add.isPending} onClick={() => add.mutate(selectable)}>{t("purchases.addQueued", { n: selectable.length })}</Button>}
      <PurchaseQueue workspaceOpen={workspaceOpen} onOpened={onOpened} />
      {!!data?.held?.length && <details className="border-t px-4 py-2 text-sm">
        <summary>{t("purchases.held", { n: data.held.length })}</summary>
        <ul>{data.held.map(it => <li className="flex items-center justify-between gap-2 py-1" key={it.path}>
          <span>{it.path} · {it.state === "ignored" ? t("purchases.ignored") : t("purchases.deferred")}</span>
          <Button size="sm" disabled={change.isPending} onClick={() => change.mutate({ path: it.path, state: "inbox" })}>{t("purchases.restore")}</Button>
        </li>)}</ul>
      </details>}
      {data?.error && <p className="border-t border-zinc-200 px-4 py-2 text-xs text-red-700 dark:border-zinc-800 dark:text-red-400">{t.msg(data.error)}</p>}
      {data?.last_check && (
        <p className="border-t border-zinc-200 px-4 py-1.5 text-xs text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
          {t("common.lastCheck", { when: fmtDateTime(data.last_check) })}
          {data.interval_min > 0 && (
            <>
              {" · "}
              <Link to="/settings" search={{ tab: "automation", section: "purchases" }} className="link" data-testid="purchases-interval-link">
                {t("common.everyMin", { n: data.interval_min })}
              </Link>
            </>
          )}
        </p>
      )}
    </section>
  );
}
