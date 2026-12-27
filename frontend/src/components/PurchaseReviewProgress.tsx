import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { PathText } from "./ui/PathText";
import { Progress } from "./ui/Progress";

export function PurchaseReviewProgress({ id, confirming }: { id: string; confirming: boolean }) {
  const t = useT();
  const status = useQuery({
    queryKey: ["purchase-review", id],
    queryFn: () => api.purchaseReviewProgress(id),
    refetchInterval: 500, gcTime: 0, retry: false,
  });
  const stop = useMutation({ mutationFn: () => api.stopPurchaseReview(id) });
  const info = status.data;
  const sources = info?.phase === "sources";
  const done = (sources ? info?.completed : info?.done) ?? 0;
  const total = sources ? info?.purchases : info?.total;
  const stopping = stop.isPending || stop.data?.cancelled;
  const path = info?.path || info?.purchase;
  return <Dialog open busy size="sm" testId="purchase-review-progress" onClose={() => {}}
    title={t(confirming ? "purchases.rechecking" : "purchases.checking")}
    footer={<Button disabled={stopping || (!info && !status.error)} onClick={() => stop.mutate()}>
      {stopping ? t("common.stoppingCheck") : t("common.stop")}
    </Button>}>
    <Progress done={done} total={total}
      label={t(sources ? "archive.checkSources" : "purchases.verifying")}
      detail={total ? Math.round(100 * done / total) + "%" : undefined} />
    {info?.purchases != null && <div className="flex flex-wrap justify-between gap-2 text-sm tabular-nums">
      <span>{t("purchases.progress", { n: info.completed, total: info.purchases })}</span>
      {!sources && !!total && <span>{t("purchases.files", { n: done, total })}</span>}
    </div>}
    {path && <PathText path={path} className="text-xs" />}
    {(stop.error || status.error) && <p role="alert" className="text-sm">{(stop.error ?? status.error)?.message}</p>}
  </Dialog>;
}
