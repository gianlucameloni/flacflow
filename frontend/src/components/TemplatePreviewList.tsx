import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";

/** Debounced live preview of a path template on real workspace tracks. */
export function TemplatePreviewList({
  template,
  ext,
  albumId,
  limit = 8,
  prefix,
}: {
  template: string;
  ext: string;
  /** base path shown before each rendered path (the full destination path) */
  prefix?: string;
  albumId?: number;
  limit?: number;
}) {
  const [debounced, setDebounced] = useState(template);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(template), 250);
    return () => clearTimeout(t);
  }, [template]);
  const ws = useQuery({ queryKey: ["workspace"], queryFn: api.workspace });
  const loaded = ws.data?.status === "loaded";
  const preview = useQuery({
    queryKey: ["template-preview", debounced, ext, albumId ?? null, limit],
    queryFn: () => api.templatePreview({ template: debounced, ext, limit, album_id: albumId }),
    enabled: loaded,
    retry: false,
  });
  const data = preview.data;
  return (
    <div className="space-y-1">
      {!loaded && <p className="text-sm text-zinc-500 dark:text-zinc-400">Apri un workspace per vedere l'anteprima su tracce reali.</p>}
      {data && !data.ok && data.error && (
        <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200">
          <div>
            {data.error.message} (posizione {data.error.position})
          </div>
          <pre className="font-mono text-xs">
            {debounced}
            {"\n"}
            {" ".repeat(data.error.position)}^
          </pre>
        </div>
      )}
      {data?.warnings.map((w) => (
        <p key={w} className="flex items-center gap-1 text-sm text-amber-700 dark:text-amber-400">
          <AlertTriangle size={14} aria-hidden /> {w}
        </p>
      ))}
      {data?.ok && (
        <ul className="space-y-1 font-mono text-xs" data-testid="template-preview">
          {data.items.map((i) => (
            <li key={i.track_id}>
              {prefix && <span className="text-zinc-500 dark:text-zinc-400">{prefix.replace(/\/+$/, "")}/</span>}
              {i.path || <span className="text-red-700 dark:text-red-400">(percorso vuoto)</span>}
              {i.empty_vars.length > 0 && (
                <span className="ml-2 text-amber-700 dark:text-amber-400">vuote: {i.empty_vars.join(", ")}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
