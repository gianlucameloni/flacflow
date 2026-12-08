import type { TrackIntegrity } from "../api/types";
import { INTEGRITY_LABEL, flacSummary, hasTechnicalDetail } from "../lib";
import { IntegrityIcon } from "./StatusIcons";
import { msgText, translate } from "../i18n";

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
