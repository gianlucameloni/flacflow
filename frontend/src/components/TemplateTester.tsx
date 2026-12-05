import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";

const EXAMPLE = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}";

/** Small live tester for the path-template syntax (full editor comes with the export profiles). */
export function TemplateTester() {
  const [template, setTemplate] = useState(EXAMPLE);
  const [debounced, setDebounced] = useState(template);
  const [ext, setExt] = useState("mp3");
  const [albumId, setAlbumId] = useState<number | "">("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(template), 250);
    return () => clearTimeout(t);
  }, [template]);
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false });
  const preview = useQuery({
    queryKey: ["template-preview", debounced, ext, albumId],
    queryFn: () => api.templatePreview({ template: debounced, ext, limit: 10, album_id: albumId === "" ? undefined : albumId }),
    enabled: !albums.error,
    retry: false,
  });
  const data = preview.data;
  return (
    <div className="card space-y-3 p-4">
      <h2 className="text-lg font-semibold">Prova template</h2>
      <p className="text-sm text-zinc-500">
        Variabili: <code>{"{album}"}</code>, <code>{"{track:02}"}</code>, <code>{"{albumartist|artist}"}</code>, condizionali{" "}
        <code>{"{year?[{year}] }"}</code> / <code>{"{!multidisc?…}"}</code>, derivate: year, disc, disctotal, track, tracktotal,
        multidisc, ext, provider, samplerate, bitdepth. <code>{"{{"}</code> e <code>{"}}"}</code> = graffe letterali.
      </p>
      <textarea
        className="w-full rounded-md border border-zinc-300 bg-white p-2 font-mono text-sm dark:border-zinc-700 dark:bg-zinc-950"
        rows={2}
        value={template}
        spellCheck={false}
        onChange={(e) => setTemplate(e.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        <select className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-900" value={ext} onChange={(e) => setExt(e.target.value)}>
          <option value="mp3">.mp3</option>
          <option value="flac">.flac</option>
        </select>
        <select
          className="max-w-sm rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-900"
          value={albumId}
          onChange={(e) => setAlbumId(e.target.value === "" ? "" : Number(e.target.value))}
        >
          <option value="">Primi album del workspace</option>
          {(albums.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name ?? a.folder_name}
            </option>
          ))}
        </select>
      </div>
      {albums.error && <p className="text-sm text-zinc-500">Apri un workspace per vedere l'anteprima su tracce reali.</p>}
      {data && !data.ok && data.error && (
        <div className="rounded-md border border-red-300 bg-red-50 p-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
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
        <p key={w} className="text-sm text-amber-700 dark:text-amber-400">
          ⚠ {w}
        </p>
      ))}
      {data?.ok && (
        <ul className="space-y-1 font-mono text-xs">
          {data.items.map((i) => (
            <li key={i.track_id}>
              {i.path || <span className="text-red-600">(percorso vuoto)</span>}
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
