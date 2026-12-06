import { Loader2 } from "lucide-react";
import type { ReactElement } from "react";
import type { AlbumIntegrity, TrackIntegrity } from "../api/types";
import { INTEGRITY_LABEL, flacSummary, hasTechnicalDetail } from "../lib";
import { IntegrityIcon } from "./StatusIcons";
import { Badge } from "./ui/Badge";

/** Album-list badge: corrupt / failed / unverifiable / in progress / ok. Icon + text, never colour alone. */
export function IntegrityBadge({ integrity }: { integrity: AlbumIntegrity }) {
  const busy = integrity.pending + integrity.running;
  const bits: ReactElement[] = [];
  if (integrity.corrupt > 0)
    bits.push(
      <Badge key="c" tone="error" data-integrity="corrupt" title="File sorgente corrotti: l'export è bloccato (si può forzare per singola traccia)">
        <IntegrityIcon status="corrupt" />
        {integrity.corrupt} {integrity.corrupt === 1 ? "corrotta" : "corrotte"}
      </Badge>,
    );
  if (integrity.error > 0)
    bits.push(
      <Badge key="e" tone="error" data-integrity="error" title="Il controllo non è riuscito per alcune tracce">
        <IntegrityIcon status="error" />
        {integrity.error} {integrity.error === 1 ? "controllo fallito" : "controlli falliti"}
      </Badge>,
    );
  if (integrity.unverifiable > 0)
    bits.push(
      <Badge key="u" tone="warn" data-integrity="unverifiable" title="MD5 dello STREAMINFO assente: il file si decodifica ma non si può confrontare l'audio">
        <IntegrityIcon status="unverifiable" />
        {integrity.unverifiable} {integrity.unverifiable === 1 ? "non verificabile" : "non verificabili"}
      </Badge>,
    );
  if (busy > 0)
    bits.push(
      <Badge key="b" tone="info" data-integrity="busy" title="Verifica di integrità in corso">
        <Loader2 size={12} aria-hidden className="animate-spin" />
        verifica {integrity.total - busy}/{integrity.total}
      </Badge>,
    );
  if (bits.length === 0 && integrity.total > 0 && integrity.ok === integrity.total)
    bits.push(
      <Badge key="o" tone="ok" data-integrity="ok" title="Tutti i file superano flac -t">
        <IntegrityIcon status="ok" />
        integro
      </Badge>,
    );
  return <>{bits}</>;
}

/** Grid cell: icon + label, tooltip = Italian summary of the flac message + the technical text. */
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

/** Tooltip text: status, Italian summary and (when translated) the raw technical message. */
export function integrityTitle(integrity: TrackIntegrity): string {
  const head = INTEGRITY_LABEL[integrity.status] ?? integrity.status;
  const sum = flacSummary(integrity.message);
  if (!sum) return head;
  return hasTechnicalDetail(integrity.message) ? `${head}: ${sum}\nDettaglio tecnico: ${integrity.message}` : `${head}: ${sum}`;
}
