import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Archive, Folder, Inbox, RefreshCw } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { PurchaseItem } from "../api/types";
import { fmtDateTime, fmtSize } from "../lib";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { toast } from "./Toast";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

const AUTO_LABEL: Record<NonNullable<PurchaseItem["auto"]>["status"], string> = {
  queued: "In coda per la modalità automatica",
  running: "Elaborazione automatica in corso",
  done: "Elaborato in automatico",
  needs_attention: "Richiede intervento",
};

/** Outcome of the automatic mode (DESIGN 14.11), with the reason when it stopped. */
function AutoLine({ auto }: { auto: NonNullable<PurchaseItem["auto"]> }) {
  const tone = auto.status === "needs_attention" ? "warn" : auto.status === "done" ? "ok" : "info";
  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-0.5 pl-6 text-xs" data-testid="purchase-auto">
      <Badge tone={tone}>{AUTO_LABEL[auto.status]}</Badge>
      {auto.provider && <span className="text-zinc-500 dark:text-zinc-400">{auto.provider}</span>}
      {auto.reason && <span className="min-w-0 flex-1 text-zinc-700 dark:text-zinc-300">{auto.reason}</span>}
    </div>
  );
}

/** Header bell: new purchases found in the source (DESIGN 13.6). */
export function PurchasesBell() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const closedAt = useRef(0);
  const q = useQuery({ queryKey: ["purchases"], queryFn: api.purchases, refetchInterval: 60_000 });
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const workspaceOpen = !!ws.data && ws.data.status !== "empty";
  const data = q.data;
  const set = (v: typeof data) => qc.setQueryData(["purchases"], v);
  const check = useMutation({
    mutationFn: api.checkPurchases,
    onSuccess: (v) => {
      set(v);
      toast(
        v.found
          ? v.found === 1
            ? "Trovato 1 nuovo acquisto"
            : `Trovati ${v.found} nuovi acquisti`
          : v.count > 0
            ? "Nessun altro nuovo acquisto"
            : "Nessun nuovo acquisto",
      );
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const ignore = useMutation({
    mutationFn: (paths: string[] | null) => api.ignorePurchases(paths),
    onSuccess: set,
    onError: (e) => toast(errMsg(e), "error"),
  });
  const open = useMutation({
    mutationFn: (path: string) => api.openWorkspace(path),
    onSuccess: () => {
      setAnchor(null);
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void navigate({ to: "/" });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const count = data?.count ?? 0;
  const close = () => {
    closedAt.current = Date.now();
    setAnchor(null);
  };
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost btn-icon relative"
        aria-label={count ? `Nuovi acquisti: ${count}` : "Nuovi acquisti"}
        aria-haspopup="dialog"
        aria-expanded={anchor !== null}
        title="Nuovi acquisti"
        data-testid="purchases-bell"
        onClick={(e) => {
          if (anchor || Date.now() - closedAt.current < 250) return;
          setAnchor(anchorOf(e.currentTarget));
        }}
      >
        <Inbox size={18} aria-hidden />
        {count > 0 && (
          <span
            className="absolute -right-1 -top-1 min-w-4 rounded-full bg-indigo-600 px-1 text-center text-[10px] font-semibold leading-4 text-white"
            data-testid="purchases-count"
          >
            {count > 99 ? "99+" : count}
          </span>
        )}
      </button>
      {anchor && (
        <Popover
          anchor={{ ...anchor, x: Math.max(8, (anchor.right ?? anchor.x) - 420) }}
          onClose={close}
          label="Nuovi acquisti"
          className="w-[420px] max-w-[calc(100vw-16px)]"
        >
          <div data-testid="purchases-panel">
            <div className="flex items-center gap-2 border-b border-zinc-200 px-3 py-2 dark:border-zinc-800">
              <h2 className="text-sm font-semibold">Nuovi acquisti</h2>
              <div className="ml-auto flex gap-1">
                <Button size="sm" icon={RefreshCw} disabled={check.isPending} onClick={() => check.mutate()} data-testid="purchases-check">
                  {check.isPending ? "Controllo…" : "Controlla ora"}
                </Button>
                <Button size="sm" disabled={count === 0 || ignore.isPending} onClick={() => ignore.mutate(null)} title="Fino al prossimo riavvio di FlacFlow" data-testid="purchases-ignore-all">
                  Ignora tutti
                </Button>
              </div>
            </div>
            {count === 0 ? (
              <p className="px-3 py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">
                Nessun nuovo acquisto.
                {data && data.interval_min === 0 && " Il controllo automatico è spento (Impostazioni › Generali)."}
              </p>
            ) : (
              <ul className="max-h-[60vh] divide-y divide-zinc-100 overflow-auto dark:divide-zinc-800">
                {data?.items.map((it) => (
                  <li key={it.path} className="space-y-1 px-3 py-2" data-testid="purchase-item">
                    <div className="flex items-start gap-2">
                      {it.kind === "zip" ? (
                        <Archive size={16} aria-hidden className="mt-0.5 shrink-0 text-zinc-500 dark:text-zinc-400" />
                      ) : (
                        <Folder size={16} aria-hidden className="mt-0.5 shrink-0 text-zinc-500 dark:text-zinc-400" />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium" title={it.path}>
                          {it.name}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                          <Badge tone={it.kind === "zip" ? "info" : "neutral"}>{it.kind === "zip" ? "ZIP" : "Cartella"}</Badge>
                          <span>{it.flac_count} FLAC</span>
                          <span>{fmtSize(it.size)}</span>
                          <span title={it.found_at}>trovato {fmtDateTime(it.found_at)}</span>
                        </div>
                      </div>
                    </div>
                    {it.auto && <AutoLine auto={it.auto} />}
                    <div className="flex justify-end gap-1">
                      <Button size="sm" onClick={() => ignore.mutate([it.path])} disabled={ignore.isPending}>
                        Ignora
                      </Button>
                      <span title={workspaceOpen ? "Chiudi prima il workspace aperto" : undefined}>
                        <Button
                          size="sm"
                          variant="primary"
                          disabled={workspaceOpen || open.isPending}
                          onClick={() => open.mutate(it.path)}
                          data-testid="purchase-open"
                        >
                          Apri come workspace
                        </Button>
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {data?.error && <p className="border-t border-zinc-200 px-3 py-2 text-xs text-red-700 dark:border-zinc-800 dark:text-red-400">{data.error}</p>}
            {data?.last_check && (
              <p className="border-t border-zinc-200 px-3 py-1.5 text-xs text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
                Ultimo controllo: {fmtDateTime(data.last_check)}
                {data.interval_min > 0 ? ` · ogni ${data.interval_min} min` : ""}
              </p>
            )}
          </div>
        </Popover>
      )}
    </>
  );
}
