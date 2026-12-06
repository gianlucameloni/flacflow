import { AlertTriangle, Info, XCircle } from "lucide-react";
import type { AlbumDiff, PlanWarning, TagDiffEntry } from "../api/types";

const join = (v: string[]) => v.join(" ; ");

function Entry({ e }: { e: TagDiffEntry }) {
  const respelled = e.old_key !== null && e.old_key !== e.key;
  return (
    <div className="flex flex-wrap items-center gap-x-2 font-mono text-xs">
      <span className="w-40 shrink-0 truncate font-semibold" title={respelled ? `${e.old_key} → ${e.key}` : e.key}>
        {respelled ? (
          <>
            <span className="text-red-700 line-through dark:text-red-400">{e.old_key}</span> → {e.key}
          </>
        ) : (
          e.key
        )}
      </span>
      {e.kind === "added" && (
        <span className="rounded bg-emerald-100 px-1 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300">
          + {join(e.new)}
        </span>
      )}
      {e.kind === "removed" && (
        <span className="text-red-700 line-through dark:text-red-400">{join(e.old) || "(vuoto)"}</span>
      )}
      {e.kind === "changed" && join(e.old) !== join(e.new) && (
        <>
          <span className="text-red-700 line-through dark:text-red-400">{join(e.old) || "(vuoto)"}</span>
          <span className="text-zinc-500 dark:text-zinc-400">→</span>
          <span className="rounded bg-emerald-100 px-1 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300">
            {join(e.new) || "(vuoto)"}
          </span>
        </>
      )}
      {e.kind === "changed" && join(e.old) === join(e.new) && <span className="text-zinc-500 dark:text-zinc-400">{join(e.new)}</span>}
    </div>
  );
}

const SEV: Record<string, string> = {
  error: "text-red-700 dark:text-red-400",
  warning: "text-amber-700 dark:text-amber-400",
  info: "text-zinc-500 dark:text-zinc-400",
};

function Warnings({ warnings, names }: { warnings: PlanWarning[]; names: Record<string, string> }) {
  if (warnings.length === 0) return null;
  // group identical messages
  const groups = new Map<string, { w: PlanWarning; tracks: string[] }>();
  for (const w of warnings) {
    const key = `${w.severity}|${w.rule}|${w.message}`;
    const g = groups.get(key) ?? { w, tracks: [] };
    if (w.track_id !== null) g.tracks.push(names[String(w.track_id)] ?? `#${w.track_id}`);
    groups.set(key, g);
  }
  return (
    <ul className="mt-2 space-y-0.5 text-xs">
      {[...groups.values()].map(({ w, tracks }, i) => (
        <li key={i} className={`flex items-start gap-1 ${SEV[w.severity]}`}>
          {w.severity === "error" ? (
            <XCircle size={14} aria-label="Errore" className="mt-0.5 shrink-0" />
          ) : w.severity === "warning" ? (
            <AlertTriangle size={14} aria-label="Avviso" className="mt-0.5 shrink-0" />
          ) : (
            <Info size={14} aria-label="Informazione" className="mt-0.5 shrink-0" />
          )}
          <span>
            {w.message}
            {tracks.length > 0 && (
              <span className="text-zinc-500 dark:text-zinc-400" title={tracks.join("\n")}>
                {" "}
                — {tracks.length === 1 ? tracks[0] : `${tracks.length} tracce`}
              </span>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Diff grouped by album/track (old → new, removed struck through, added highlighted) + warnings. */
export function DiffView({ albums }: { albums: AlbumDiff[] }) {
  return (
    <div className="space-y-4">
      {albums.map((a) => (
        <section key={a.album_id} className="rounded-md border border-zinc-200 dark:border-zinc-700">
          <header className="flex flex-wrap items-center gap-2 border-b border-zinc-200 bg-zinc-50 px-3 py-2 dark:border-zinc-700 dark:bg-zinc-800/50">
            <h3 className="font-medium">{a.album_name}</h3>
            <span className="text-xs text-zinc-500 dark:text-zinc-400">
              {a.provider_name ?? "nessun provider"} · {a.tracks.length} / {a.track_count} tracce da modificare
            </span>
          </header>
          <div className="space-y-3 p-3">
            {a.tracks.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">Nessuna modifica.</p>}
            {a.tracks.map((t) => (
              <div key={t.track_id}>
                <div className="mb-1 text-sm">
                  <span className="font-mono text-xs text-zinc-500 dark:text-zinc-400">{t.filename}</span>
                  {t.title && <span className="ml-2 text-zinc-700 dark:text-zinc-300">{t.title}</span>}
                </div>
                <div className="space-y-0.5 border-l-2 border-zinc-200 pl-3 dark:border-zinc-700">
                  {t.tags.map((e) => (
                    <Entry key={e.key} e={e} />
                  ))}
                  {t.pictures && (
                    <div className="font-mono text-xs">
                      <span className="inline-block w-40 font-semibold">Copertine</span>
                      <span className="text-red-700 line-through dark:text-red-400">{t.pictures.before.length}</span>
                      <span className="text-zinc-500 dark:text-zinc-400"> → </span>
                      <span className="rounded bg-emerald-100 px-1 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300">
                        {t.pictures.after.length}
                      </span>
                    </div>
                  )}
                </div>
              </div>
            ))}
            <Warnings warnings={a.warnings} names={a.track_names} />
          </div>
        </section>
      ))}
    </div>
  );
}
