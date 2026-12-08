import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { TemplateFunctionsHelp } from "./TemplateFunctionsHelp";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";

// i18n-ignore (template syntax)
const EXAMPLE = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}";

/** Small live tester for the path-template syntax (full editor comes with the export profiles). */
export function TemplateTester() {
  const t = useT();
  const [template, setTemplate] = useState(EXAMPLE);
  const [debounced, setDebounced] = useState(template);
  const [ext, setExt] = useState("mp3");
  const [albumId, setAlbumId] = useState<number | "">("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(template), 250);
    return () => clearTimeout(t);
  }, [template]);
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: wsLoaded });
  const preview = useQuery({
    queryKey: ["template-preview", debounced, ext, albumId],
    queryFn: () => api.templatePreview({ template: debounced, ext, limit: 10, album_id: albumId === "" ? undefined : albumId }),
    enabled: !albums.error,
    retry: false,
  });
  const data = preview.data;
  return (
    <div className="card space-y-3 p-4">
      <h2 className="text-lg font-semibold">{t("common.testTemplate")}</h2>
      <p className="text-sm text-zinc-500 dark:text-zinc-400">
        {t.rich("export.templateHelp", {
          album: <code>{"{album}"}</code>,
          track: <code>{"{track:02}"}</code>,
          alt: <code>{"{albumartist|artist}"}</code>,
          cond1: <code>{"{year?[{year}] }"}</code>,
          cond2: <code>{"{!multidisc?…}"}</code>,
          open: <code>{"{{"}</code>,
          close: <code>{"}}"}</code>,
        })}
      </p>
      <TemplateFunctionsHelp />
      <textarea
        className="input font-mono"
        aria-label={t("common.template")}
        rows={2}
        value={template}
        spellCheck={false}
        onChange={(e) => setTemplate(e.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        <select className="select w-auto" aria-label={t("export.extension")} value={ext} onChange={(e) => setExt(e.target.value)}>
          <option value="mp3">.mp3</option>
          <option value="flac">.flac</option>
        </select>
        <select
          className="select w-auto max-w-sm"
          aria-label={t("common.testAlbum")}
          value={albumId}
          onChange={(e) => setAlbumId(e.target.value === "" ? "" : Number(e.target.value))}
        >
          <option value="">{t("export.firstAlbumsOf")}</option>
          {(albums.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name ?? a.folder_name}
            </option>
          ))}
        </select>
      </div>
      {albums.error && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("export.openAWorkspaceToSee")}</p>}
      {data && !data.ok && data.error && (
        <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-200">
          <div>
            {t.msg(data.error.message)} ({t("export.position", { n: data.error.position })})
          </div>
          <pre className="font-mono text-xs">
            {debounced}
            {"\n"}
            {" ".repeat(data.error.position)}^
          </pre>
        </div>
      )}
      {data?.warnings.map((w, i) => (
        <p key={i} className="flex items-center gap-1 text-sm text-amber-700 dark:text-amber-400">
          <AlertTriangle size={14} aria-hidden /> {t.msg(w)}
        </p>
      ))}
      {data?.ok && (
        <ul className="space-y-1 font-mono text-xs">
          {data.items.map((i) => (
            <li key={i.track_id}>
              {i.path || <span className="text-red-700 dark:text-red-400">{t("export.emptyPath")}</span>}
              {i.empty_vars.length > 0 && (
                <span className="ml-2 text-amber-700 dark:text-amber-400">{t("export.emptyVars", { list: i.empty_vars.join(", ") })}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
