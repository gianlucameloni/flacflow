import type { ReactElement } from "react";
import type { AlbumIntegrity, TrackIntegrity } from "../api/types";
import { INTEGRITY_ICON, INTEGRITY_LABEL } from "../lib";

/** Album-list badge: corrupt / unverifiable / in progress / ok. */
export function IntegrityBadge({ integrity }: { integrity: AlbumIntegrity }) {
  const busy = integrity.pending + integrity.running;
  const bits: ReactElement[] = [];
  if (integrity.corrupt > 0)
    bits.push(
      <span key="c" className="badge !bg-red-100 !text-red-800 dark:!bg-red-900/40 dark:!text-red-300" data-integrity="corrupt" title="File sorgente corrotti: l'export è bloccato (si può forzare per singola traccia)">
        {integrity.corrupt} {integrity.corrupt === 1 ? "corrotta" : "corrotte"}
      </span>,
    );
  if (integrity.error > 0)
    bits.push(
      <span key="e" className="badge !bg-red-100 !text-red-800 dark:!bg-red-900/40 dark:!text-red-300" data-integrity="error" title="Il controllo non è riuscito per alcune tracce">
        {integrity.error} controlli falliti
      </span>,
    );
  if (integrity.unverifiable > 0)
    bits.push(
      <span key="u" className="badge !bg-amber-100 !text-amber-800 dark:!bg-amber-900/40 dark:!text-amber-300" data-integrity="unverifiable" title="MD5 dello STREAMINFO assente: il file si decodifica ma non si può confrontare l'audio">
        {integrity.unverifiable} non verificabili
      </span>,
    );
  if (busy > 0)
    bits.push(
      <span key="b" className="badge" data-integrity="busy" title="Controllo di integrità in corso">
        ⟳ verifica {integrity.total - busy}/{integrity.total}
      </span>,
    );
  if (bits.length === 0 && integrity.total > 0 && integrity.ok === integrity.total)
    bits.push(
      <span key="o" className="badge !bg-green-100 !text-green-800 dark:!bg-green-900/40 dark:!text-green-300" data-integrity="ok" title="Tutti i file superano flac -t">
        ✓ integro
      </span>,
    );
  return <>{bits}</>;
}

const TONE: Record<string, string> = {
  ok: "text-green-600 dark:text-green-400",
  corrupt: "font-bold text-red-600 dark:text-red-400",
  error: "font-bold text-red-600 dark:text-red-400",
  unverifiable: "font-bold text-amber-600 dark:text-amber-400",
  running: "text-indigo-600 dark:text-indigo-400",
  pending: "text-zinc-400",
};

/** Grid cell: icon + label, tooltip = the flac message. */
export function IntegrityCell({ integrity }: { integrity: TrackIntegrity }) {
  const s = integrity.status;
  const title = [INTEGRITY_LABEL[s], integrity.message].filter(Boolean).join(": ");
  return (
    <span className="flex items-center gap-1.5 truncate text-xs" title={title} data-integrity={s}>
      <span className={`w-4 text-center ${TONE[s] ?? ""}`}>{INTEGRITY_ICON[s]}</span>
      <span className="truncate">{INTEGRITY_LABEL[s]}</span>
    </span>
  );
}
