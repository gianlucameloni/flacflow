import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { PurchaseReviewIssues } from "../api/types";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { PathText } from "./ui/PathText";

function Files({ title, paths }: { title: string; paths?: string[] }) {
  if (!paths?.length) return null;
  return <section className="space-y-1">
    <h3 className="font-medium">{title}</h3>
    <ul className="max-h-40 space-y-1 overflow-auto text-xs">
      {paths.map(path => <li key={path}><PathText path={path} /></li>)}
    </ul>
  </section>;
}

export function PurchaseDetails({ path, match, issues, onClose }: {
  path: string; match?: "full" | "partial" | "none"; issues?: PurchaseReviewIssues; onClose: () => void;
}) {
  const t = useT();
  const { data, error, isPending } = useQuery({
    queryKey: ["purchase-diagnosis", path], queryFn: () => api.purchaseDiagnosis(path), gcTime: 0,
  });
  return <Dialog open size="md" title={t("purchases.why")} onClose={onClose} testId="purchase-details"
    footer={<Button onClick={onClose}>{t("common.close")}</Button>}>
    <PathText path={path} className="block text-xs" />
    {isPending && <p role="status">{t("common.loading")}</p>}
    {error && <p role="alert">{error.message}</p>}
    {data === null && <p>{t("purchases.refreshDetails")}</p>}
    {data && <div className="space-y-3 text-sm">
      {data.restored && <p>{t("purchases.restoredReason")}</p>}
      {data.attention && <p>{t("purchases.attentionReason")}</p>}
      {!data.complete && <p>{t("purchases.incomplete")}</p>}
      <p>{t("purchases.coverage", { n: data.covered, total: data.total })}</p>
      <Files title={t("purchases.sourceChanged")} paths={data.problems.changed} />
      <Files title={t("purchases.sheetMissing")} paths={data.problems.missing} />
      <Files title={t("purchases.unrecorded")} paths={data.problems.unrecorded} />
      {match === "full" ? <p>{t("purchases.allVerified")}</p> : match ? <>
        <p>{t("purchases.historyExamples")}</p>
        <Files title={t("purchases.unavailableOutput")} paths={issues?.unavailableOutput} />
        <Files title={t("purchases.changedOutput")} paths={issues?.changedOutput} />
        <Files title={t("purchases.noVerifiedCopy")} paths={issues?.unmatched} />
      </> : <p>{t("purchases.checkHint")}</p>}
    </div>}
  </Dialog>;
}
