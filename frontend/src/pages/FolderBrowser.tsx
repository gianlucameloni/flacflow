import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowUp, Check, Folder } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { fmtDateTime, fmtDay, fmtSize } from "../lib";

function ExportedBadge({ info }: { info: { last_at: string; exported: number; total: number } | null }) {
  if (!info) return null;
  const full = info.exported >= info.total;
  return (
    <Badge data-testid="exported-badge" tone={full ? "ok" : "warn"} title={`Ultimo export: ${fmtDateTime(info.last_at)}`}>
      {full && <Check size={12} aria-hidden />}
      {full ? `esportato il ${fmtDay(info.last_at)}` : `parzialmente (${info.exported}/${info.total})`}
    </Badge>
  );
}

export function FolderBrowser() {
  const [path, setPath] = useState("");
  const qc = useQueryClient();
  const browse = useQuery({ queryKey: ["browse", path], queryFn: () => api.browse(path) });
  const open = useMutation({ meta: { inline: true },
    mutationFn: (p: string) => api.openWorkspace(p),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspace"] }),
  });

  const crumbs = path ? path.split("/") : [];
  const data = browse.data;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Workspace"
        subtitle="Scegli una sottocartella (o un archivio ZIP) della sorgente: tutti i FLAC al suo interno verranno caricati. I file originali non vengono mai modificati."
      />

      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-1 border-b border-zinc-200 px-4 py-2 text-sm dark:border-zinc-800">
          <button className="rounded px-1.5 py-0.5 font-medium hover:bg-zinc-100 dark:hover:bg-zinc-800" onClick={() => setPath("")}>
            Sorgente
          </button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-1">
              <span className="text-zinc-500 dark:text-zinc-400">/</span>
              <button
                className="rounded px-1.5 py-0.5 hover:bg-zinc-100 dark:hover:bg-zinc-800"
                onClick={() => setPath(crumbs.slice(0, i + 1).join("/"))}
              >
                {c}
              </button>
            </span>
          ))}
          <div className="ml-auto">
            <Button
              variant="primary"
              disabled={open.isPending || !data || (data.entries.length === 0 && data.direct_flac_count === 0)}
              onClick={() => open.mutate(path)}
            >
              Apri come workspace
            </Button>
          </div>
        </div>

        {browse.isLoading && (
          <p className="flex items-center gap-2 p-4 text-sm text-zinc-500 dark:text-zinc-400">
            <Spinner /> Caricamento…
          </p>
        )}
        {browse.error && <Alert tone="error" className="m-4">{browse.error.message}</Alert>}
        {open.error && <Alert tone="error" className="m-4">{open.error.message}</Alert>}

        {data && (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {path !== "" && (
              <li>
                <button
                  className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
                  onClick={() => setPath(data.parent ?? "")}
                >
                  <ArrowUp size={14} aria-hidden /> Su di un livello
                </button>
              </li>
            )}
            {data.direct_flac_count > 0 && (
              <li className="px-4 py-2 text-sm text-zinc-500 dark:text-zinc-400">
                Questa cartella contiene direttamente {data.direct_flac_count} file FLAC.
              </li>
            )}
            {data.entries.length === 0 && (
              <li className="px-4 py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">Nessuna sottocartella.</li>
            )}
            {data.entries.map((e) =>
              e.kind === "zip" ? (
                <li key={e.path} className="flex items-center gap-2 px-4 py-1.5 hover:bg-zinc-50 dark:hover:bg-zinc-800/60" data-testid="zip-entry">
                  <div className="flex flex-1 flex-wrap items-center gap-2 py-1 text-sm">
                    <Archive size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
                    <span className="font-medium">{e.name}</span>
                    <Badge tone="info">ZIP</Badge>
                    {e.error ? (
                      <Badge tone="error" title={e.error}>
                        non leggibile
                      </Badge>
                    ) : (
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {e.flac_count}
                        {e.capped ? "+" : ""} FLAC · {fmtSize(e.size ?? 0)}
                      </span>
                    )}
                    <ExportedBadge info={e.exported} />
                  </div>
                  <Button disabled={open.isPending || e.flac_count === 0} onClick={() => open.mutate(e.path)}>
                    Apri come workspace
                  </Button>
                </li>
              ) : (
              <li key={e.path} className="flex items-center gap-2 px-4 py-1.5 hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
                <button className="flex flex-1 items-center gap-2 py-1 text-left text-sm" onClick={() => setPath(e.path)}>
                  <Folder size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
                  <span className="font-medium">{e.name}</span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    {e.flac_count}
                    {e.capped ? "+" : ""} FLAC
                  </span>
                  <ExportedBadge info={e.exported} />
                </button>
                <Button disabled={open.isPending || e.flac_count === 0} onClick={() => open.mutate(e.path)}>
                  Apri come workspace
                </Button>
              </li>
              ),
            )}
          </ul>
        )}
      </div>
    </div>
  );
}
