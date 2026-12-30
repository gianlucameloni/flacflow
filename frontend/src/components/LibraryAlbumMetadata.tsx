import { Check, ChevronLeft, ChevronRight, CircleAlert, Info, Copy, FileAudio, FileText, List, Table2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LibraryAlbum, LibraryMetadata } from "../api/types";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { fmtSize, formatDuration } from "../lib";
import { type AlbumRow, type AlbumTags, categories, filename, position } from "./libraryAlbumTags";
import { ReleaseCredits } from "./ReleaseCredits";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Segmented } from "./ui/Tabs";
import { FilterChip } from "./ui/FilterChip";

type Inspect = (id?: number) => void;
const filters = ["all", "uniform", "different", "missing", "issues", "notes"] as const;
const display = (values?: string[]) => values?.join(" · ") || "—";
const defaults = ["TITLE", "ARTIST", "GENRE", "LABEL"];

function CopyValue({ value }: { value: string }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  return <Button icon={copied ? Check : Copy} size="sm" variant="ghost" iconOnly label={t("workspace.copy")}
    onClick={async () => {
      try { await navigator.clipboard.writeText(value); setCopied(true); }
      catch { toast(t("record.copyError"), "warn"); }
    }} />;
}

function Values({ label, values }: { label: string; values: string[] }) {
  return <div className="record-pair">
    <div className="min-w-0"><span className="record-key">{label}</span>
      {!values.length && <div>—</div>}
      {values.map((v, i) => <div key={i} className="whitespace-pre-wrap">{v}</div>)}
    </div>
    {!!values.length && <CopyValue value={values.join("\n")} />}
  </div>;
}

export function LibraryAlbumMetadata({ data, inspect }: { data: AlbumTags; inspect: Inspect }) {
  const t = useT();
  const [matrix, setMatrix] = useState(false);
  const [category, setCategory] = useState("all");
  const [filter, setFilter] = useState<typeof filters[number]>("all");
  const [search, setSearch] = useState("");
  const [columns, setColumns] = usePersistentState("flacflow.library.matrix", defaults);
  const { fields, rows } = data;
  const needle = search.trim().toLocaleLowerCase();
  const includes = (s: string) => s.toLocaleLowerCase().includes(needle);
  const shown = fields.filter(f => (!data.classified || category === "all" || category === f.category) &&
    (includes(f.key) || f.groups.some(g => g.values.some(includes))) &&
    (!data.classified || filter === "all" || (filter === "uniform" && f.uniform) || (filter === "different" && f.variants > 1)
      || (filter === "missing" && f.count > 0 && f.missing > 0)
      || (filter === "issues" && f.warning) || (filter === "notes" && f.note)));
  const selected = columns.flatMap(key => fields.filter(f => f.key === key));
  const visible = selected.length ? selected : fields.slice(0, 4);
  const results = rows.filter(r => visible.some(f => includes(f.key) || r.tags[f.key]?.some(includes)));
  return <div className="space-y-4">
    <ReleaseCredits fields={data.credits} rows={rows} />
    <div className="flex flex-wrap justify-between gap-3">
      <input type="search" className="input w-full sm:max-w-xs" placeholder={t("record.search")} aria-label={t("record.search")}
        value={search} onChange={e => setSearch(e.target.value)} />
      <Segmented buttons size="sm" label={t("library.columns")} value={matrix ? "matrix" : "list"} onChange={(value) => setMatrix(value === "matrix")} items={[
        { value: "list", label: <><List size={14} aria-hidden />{t("record.list")}</> },
        { value: "matrix", label: <><Table2 size={14} aria-hidden />{t("record.matrix")}</> },
      ]} />
    </div>
    {matrix ? <>
      <details className="card p-3">
        <summary className="cursor-pointer font-medium">{t("library.columns")} ({visible.length})</summary>
        <div className="mt-3 grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-2">
          {fields.map(f => <label key={f.key} className="flex items-start gap-2">
            <input type="checkbox" checked={visible.includes(f)} disabled={visible.length === 1 && visible.includes(f)}
              onChange={e => setColumns(e.target.checked ? [...visible.map(c => c.key), f.key] : visible.filter(c => c !== f).map(c => c.key))} />
            <code>{f.key}</code></label>)}
        </div>
      </details>
      <p className="record-muted">{t("record.matrixHint")}</p>
      <div className="record-matrix" tabIndex={0}>
        <table className="w-full text-left">
          <thead><tr><th scope="col">#</th>{visible.map(f => <th scope="col" key={f.key}>{f.key}</th>)}</tr></thead>
          <tbody>{results.map(({ tr, tags, partial }) => <tr key={tr.id}>
            <th scope="row"><button className="link" onClick={() => inspect(tr.id)} title={tr.title}>{position(tr)}</button></th>
            {visible.map(f => {
              const values = tags[f.key];
              const warn = !partial && (!values ? f.required :
                f.inconsistent && JSON.stringify(values) !== JSON.stringify(f.majority));
              const note = !partial && !values && f.note;
              return <td key={f.key} className={warn ? "record-warn" : ""}>
                <button className="flex w-full items-center gap-1 text-left" onClick={() => inspect(tr.id)}>
                  {(warn || partial) && <CircleAlert size={14} className="shrink-0" aria-label={t(partial ? "purchase.incomplete" : "record.exception")} />}
                  {note && <Info size={14} className="shrink-0" aria-label={t("record.recommended")} />}
                  <span className="line-clamp-3">{display(values)}</span>
                </button>
              </td>;
            })}
          </tr>)}</tbody>
        </table>
      </div>
      {!results.length && <p>{t("record.none")}</p>}
    </> : <>
      {data.classified && <div className="flex flex-wrap items-center gap-3">
        <label className="flex min-w-0 flex-wrap items-center gap-2">{t("record.category")}
          <select className="select max-w-full" value={category} onChange={e => setCategory(e.target.value)}>
            <option value="all">{t("record.allCategories")}</option>
            {categories.map(c => <option key={c} value={c}>{t(`record.${c}`)}</option>)}
          </select>
        </label>
        <div className="flex flex-wrap gap-1">{filters.map(f =>
          <FilterChip key={f} active={filter === f} onClick={() => setFilter(f)}>{t(`record.${f}`)}</FilterChip>)}</div>
      </div>}
      {filter === "missing" && <p className="record-muted">{t("record.coverageHint")}</p>}
      {!shown.length && <p>{t("record.none")}</p>}
      {categories.map(c => {
        const group = shown.filter(f => f.category === c);
        if (!group.length) return null;
        return <section key={c}>
          <h3>{data.classified ? t(`record.${c}`) : t("record.tags")} <span className="record-muted">{group.length}</span></h3>
          <div className="card divide-y divide-zinc-500/20">{group.map(f => {
            const values = f.groups.find(g => g.values.length)?.values;
            return <div key={f.key} className="record-field">
              <details>
                <summary>
                  <code>{f.key}</code>
                  <span>
                    <span className="line-clamp-2">{f.variants > 1 ? t("record.variants", { n: f.variants }) : display(values)}</span>
                    {f.required && f.missing > 0 && <small className="block">{t("record.required")}</small>}
                    {f.inconsistent && <small className="block">{t("record.inconsistent")}</small>}
                    {f.note && <small className="block">{t("record.recommended")}</small>}
                  </span>
                  <span className={f.warning ? "record-warn" : "record-muted"}>
                    {f.warning && <CircleAlert size={14} aria-hidden />} {f.unknown === rows.length ? "—" : `${f.count}/${rows.length - f.unknown}`}
                  </span>
                </summary>
                <div className="record-groups">
                  {f.groups.map((g, i) => <div className="flex flex-wrap items-center gap-2" key={i}>
                    <div className="min-w-32 whitespace-pre-wrap">{g.values.length ? display(g.values) : t("record.absent")}</div>
                    {g.tracks.map(tr => <button key={tr.id} className="link" title={tr.title}
                      onClick={() => inspect(tr.id)}>{position(tr)}</button>)}
                    {!!g.values.length && <CopyValue value={g.values.join("\n")} />}
                  </div>)}
                  {!!f.unknown && <p>{t("record.unknown", { n: f.unknown })}</p>}
                </div>
              </details>
              {f.variants === 1 && values && <CopyValue value={values.join("\n")} />}
            </div>;
          })}</div>
        </section>;
      })}
    </>}
  </div>;
}

export function LibraryTrackPanel({ row, data, inspect }: { row: AlbumRow; data: AlbumTags; inspect: Inspect }) {
  const t = useT();
  const { tr, tags } = row;
  const [tab, setTab] = useState<"tags" | "audio" | "file">("tags");
  const [diff, setDiff] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const index = data.rows.indexOf(row);
  const move = (offset: number) => inspect(data.rows[index + offset]?.tr.id);
  useEffect(() => {
    const node = panel.current;
    if (!node) return;
    node.scrollTop = 0;
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: window.innerWidth < 960 ? "start" : "nearest" });
  }, [tr.id]);
  return <aside ref={panel} tabIndex={-1} data-testid="library-track-panel" aria-label={tr.title} className="card record-panel"
    onKeyDown={e => {
      if (e.key === "Escape") inspect();
      if (e.key === "ArrowLeft" && index > 0) move(-1);
      if (e.key === "ArrowRight" && index + 1 < data.rows.length) move(1);
    }}>
    <div className="flex items-center justify-between gap-2">
      <span className="record-key">{t("record.track", { number: position(tr) })}</span>
      <div className="flex">
        <Button iconOnly icon={ChevronLeft} variant="ghost" label={t("player.previous")} disabled={!index} onClick={() => move(-1)} />
        <Button iconOnly icon={ChevronRight} variant="ghost" label={t("player.next")} disabled={index === data.rows.length - 1} onClick={() => move(1)} />
        <Button iconOnly icon={X} variant="ghost" label={t("common.close")} onClick={() => inspect()} />
      </div>
    </div>
    <h2 className="text-xl font-semibold">{tr.title}</h2>
    <p className="record-muted">{[tr.artist, formatDuration(tr.duration)].filter(Boolean).join(" · ")}</p>
    <Segmented buttons size="sm" className="my-3" label={tr.title ?? t("common.track")} value={tab} onChange={setTab}
      items={(["tags", "audio", "file"] as const).map(value => ({ value, label: t(`record.${value}`) }))} />
    {tab === "tags" ? <>
      <ReleaseCredits fields={data.credits} rows={[row]} />
      {row.partial && <Alert tone="warn">{t("purchase.incomplete")}</Alert>}
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={diff} onChange={e => setDiff(e.target.checked)} />
        {t("record.hideCommon")}</label>
      {data.fields.filter(f => (!diff || !f.uniform) && (tags[f.key] || ((f.album || f.required) && !row.partial))).map(f =>
        <Values key={f.key} label={f.key} values={tags[f.key] ?? [t("record.absent")]} />)}
    </> : tab === "audio" ? <>
      <Values label={t("library.format")} values={[tr.format]} />
      <Values label={t("record.rate")} values={[tr.sample_rate ? tr.sample_rate + " Hz" : "—"]} />
      <Values label={t("record.channels")} values={[String(tr.channels || "—")]} />
      <Values label={t("exportSettings.bitrate")} values={[tr.bitrate ? [tr.bitrate + " kb/s", tr.bitrate_mode].filter(Boolean).join(" · ") : "—"]} />
      <Values label={t("library.duration")} values={[formatDuration(tr.duration)]} />
    </> : <>
      <Values label={t("common.file")} values={[tr.path]} />
      <Values label={t("compare.size")} values={[fmtSize(tr.size)]} />
      <Values label={t("library.art")} values={[t(tr.embedded_cover ? "record.embedded" : "record.absent")]} />
    </>}
  </aside>;
}

export function LibraryFiles({ album, data, extras, inspect }: {
  album: LibraryAlbum; data: AlbumTags; extras: LibraryMetadata["extras"]; inspect: Inspect;
}) {
  const t = useT();
  return <div>
    <div className="card grid gap-x-6 px-4 sm:grid-cols-2">
      <Values label={t("record.folder")} values={[album.folder]} />
      <Values label={t("common.source")} values={[album.provider, album.source].filter((s): s is string => !!s)} />
      <Values label={t("library.format")} values={album.formats} />
      <Values label={t("record.total")} values={[fmtSize(data.rows.reduce((sum, r) => sum + r.tr.size, 0))]} />
    </div>
    <h3>{t("record.audioFiles")}</h3>
    {data.rows.map(({ tr }) => <button key={tr.id} className="record-file" onClick={() => inspect(tr.id)} title={tr.path}>
      <FileAudio size={16} aria-hidden /><span>{position(tr)} · {filename(tr.path)}</span>
      <span className="record-muted">{fmtSize(tr.size)}</span><ChevronRight size={15} aria-hidden />
    </button>)}
    {!!extras.length && <><h3>{t("record.extras")}</h3>
      {extras.map(file => <div key={file.path} className="record-file" title={file.path}>
        <FileText size={16} aria-hidden /><span>{filename(file.path)}</span>
        <span className="record-muted">{fmtSize(file.size)}</span><CopyValue value={file.path} />
      </div>)}</>}
  </div>;
}
