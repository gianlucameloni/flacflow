import { Loader2 } from "lucide-react";
import type { ReactElement } from "react";
import type { AlbumIntegrity, TrackIntegrity } from "../api/types";
import { INTEGRITY_LABEL, flacSummary, hasTechnicalDetail } from "../lib";
import { IntegrityIcon } from "./StatusIcons";
import { Badge } from "./ui/Badge";
import { msgText, translate, useT } from "../i18n";

/** Album-list badge: corrupt / failed / unverifiable / in progress / ok. Icon + text, never colour alone. */
export function IntegrityBadge({ integrity }: { integrity: AlbumIntegrity }) {
  const t = useT();
  const busy = integrity.pending + integrity.running;
  const bits: ReactElement[] = [];
  if (integrity.corrupt > 0)
    bits.push(
      <Badge key="c" tone="error" data-integrity="corrupt" title={t("common.corruptSourceFiles")}>
        <IntegrityIcon status="corrupt" />
        {t("common.corruptFN", { n: integrity.corrupt })}
      </Badge>,
    );
  if (integrity.error > 0)
    bits.push(
      <Badge key="e" tone="error" data-integrity="error" title={t("common.theCheckFailed")}>
        <IntegrityIcon status="error" />
        {integrity.error} {integrity.error === 1 ? t("common.checkFailed") : t("common.checksFailed")}
      </Badge>,
    );
  if (integrity.unverifiable > 0)
    bits.push(
      <Badge key="u" tone="warn" data-integrity="unverifiable" title={t("common.streaminfoMd5Missing")}>
        <IntegrityIcon status="unverifiable" />
        {integrity.unverifiable} {integrity.unverifiable === 1 ? t("common.notVerifiable") : t("common.notVerifiable2")}
      </Badge>,
    );
  if (busy > 0)
    bits.push(
      <Badge key="b" tone="info" data-integrity="busy" title={t("common.integrityCheckIn")}>
        <Loader2 size={12} aria-hidden className="animate-spin" />
        {t("common.verificationN", { done: integrity.total - busy, total: integrity.total })}
      </Badge>,
    );
  if (bits.length === 0 && integrity.total > 0 && integrity.ok === integrity.total)
    bits.push(
      <Badge key="o" tone="ok" data-integrity="ok" title={t("common.allFilesPass")}>
        <IntegrityIcon status="ok" />
        {t("common.intact")}
      </Badge>,
    );
  return <>{bits}</>;
}

/** Grid cell: icon + label, tooltip = summary of the flac message + the technical text. */
export function IntegrityCell({ integrity }: { integrity: TrackIntegrity }) {
  const s = integrity.status;
  const title = integrityTitle(integrity);
  return (
    <span className="flex items-center gap-1.5 truncate text-xs" title={title} data-integrity={s}>
      <IntegrityIcon status={s} />
      <span className="truncate">{INTEGRITY_LABEL[s]}</span>
    </span>
  );
}

/** Tooltip text: status, summary and (when translated) the raw technical message. */
export function integrityTitle(integrity: TrackIntegrity): string {
  const head = INTEGRITY_LABEL[integrity.status] ?? integrity.status;
  const text = msgText(integrity.message);
  const sum = flacSummary(text);
  if (!sum) return head;
  return hasTechnicalDetail(text) ? `${head}: ${sum}\n${translate("common.technicalDetail")}: ${text}` : `${head}: ${sum}`;
}
