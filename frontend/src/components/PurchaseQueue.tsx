import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export function PurchaseQueue({ workspaceOpen = false, onOpened }: { workspaceOpen?: boolean; onOpened?: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["purchases"], queryFn: api.purchases });
  const queue = data?.queue ?? [];
  const remove = useMutation({ mutationFn: (path: string) => api.purchaseQueue([path], "remove"), onSuccess: v => qc.setQueryData(["purchases"], v) });
  const open = useMutation({ mutationFn: api.openQueuedPurchase, onSuccess: () => {
    void qc.invalidateQueries({ queryKey: ["workspace"] });
    void qc.invalidateQueries({ queryKey: ["purchases"] });
    onOpened?.();
  }, onError: () => void qc.invalidateQueries({ queryKey: ["purchases"] }) });
  const first = queue[0];
  if (!first) return null;
  const available = data?.items.some(item => item.path === queue[0]);
  return <section className="space-y-2 border-t px-4 py-2 text-sm" aria-label={t("purchases.queue")}>
    <h3 className="font-semibold">{t("purchases.queue")}</h3>
    <ol className="list-decimal space-y-1 pl-5">{queue.map(path => <li key={path}>
      <span className="mr-3 break-all">{path}</span>
      <Button size="sm" disabled={open.isPending || remove.isPending} onClick={() => remove.mutate(path)}>{t("purchases.removeQueued")}</Button>
    </li>)}</ol>
    <Button size="sm" variant="primary" disabled={workspaceOpen || !available || open.isPending || remove.isPending} onClick={() => open.mutate(first)}>
      {t("purchases.openNext")}
    </Button>
    {!available && !workspaceOpen && <p>{t("purchases.queueUnavailable")}</p>}
    {(open.error || remove.error) && <p role="alert">{(open.error ?? remove.error)?.message}</p>}
  </section>;
}
