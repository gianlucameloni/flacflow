import { Link } from "@tanstack/react-router";
import { ChevronRight, Folder } from "lucide-react";
import { type CSSProperties, Fragment } from "react";
import { type AlbumSummary, destLabel, type Destination } from "../api/types";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { Cover } from "./Cover";
import { ForceToggle, LineMessages, type LineTools, OutputStatus } from "./ExportLineParts";
import { baseName, chipStates, type PreviewAlbum, type PreviewLine, type PreviewRow, rowState, stemOf } from "./exportPreviewModel";
import { PathText } from "./ui/PathText";

function Line({ line, album, dests, tools }: { line: PreviewLine; album: PreviewAlbum; dests: Destination[]; tools: LineTools }) {
  const t = useT();
  const { plan } = tools;
  const rows = dests.flatMap(d => line.cells[d] ?? []);
  const track = line.kind === "track";
  const named = rows.find(row => row.path);
  // Formats of the same track differ in the extension, which the columns already tell.
  const inAlbum = (row: PreviewRow) => {
    const relative = row.path.slice(album.folders[row.destination]?.length ?? 0);
    return track && rows.length > 1 ? stemOf(relative) : relative;
  };
  const name = named ? (track ? baseName(inAlbum(named)) : inAlbum(named)) : baseName(rows[0]!.src_rel);
  const others = named ? rows.filter(row => row.path && inAlbum(row) !== inAlbum(named)) : [];
  const target = rows.find(tools.matches) ?? rows[0]!;
  const open = rows.some(tools.isOpen);
  const pictures = [...new Set(rows.flatMap(row => row.kind === "cover" && row.artwork
    ? t("usb.external", { width: row.artwork.width, height: row.artwork.height, size: row.artwork.bytes }) : []))];
  return (
    <li className={`export-line px-3 py-1.5 text-sm ${open ? "bg-(--surface-selected)" : ""}`} data-testid="plan-line" data-line={line.key}>
      <div className="export-name min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          {track ? (
            <button type="button" className="link wrap-anywhere text-left font-medium" title={named?.path ?? rows[0]!.src_rel}
              data-testid="plan-file" aria-expanded={open} disabled={!tools.tagsAvailable}
              onClick={(e) => tools.onTags(target, e.currentTarget)}>
              {name}
            </button>
          ) : <span className="wrap-anywhere" title={named?.path}>{name}</span>}
          {track && <ForceToggle line={line} onForce={tools.onForce} />}
        </div>
        {others.map(row => (
          <p key={row.destination} className="wrap-anywhere text-xs text-zinc-500 dark:text-zinc-400">{destLabel(row.destination, plan.labels)}: {inAlbum(row)}</p>
        ))}
        {!named && <p className="text-xs text-red-700 dark:text-red-400">{t("export.noPath")}</p>}
        {pictures.map(text => <p key={text} className="text-xs text-zinc-500 dark:text-zinc-400">{text}</p>)}
      </div>
      {dests.map(d => {
        const row = line.cells[d];
        const label = destLabel(d, plan.labels);
        const missing = t(track && plan.lossy_albums?.[album.id]?.skipped.includes(d) ? "preview.lossySource" : "preview.notPlanned", { destination: label });
        return (
          <div key={d} className={`export-output flex min-w-0 items-center gap-2 ${row && !tools.matches(row) ? "opacity-50" : ""}`}
            data-testid={row ? "plan-output" : undefined} data-path={row?.path}>
            {!track && <span className="sr-only">{label}</span>}
            <span aria-hidden className="export-format text-caption font-semibold text-zinc-500 dark:text-zinc-400">{label}</span>
            {row ? <OutputStatus row={row} tools={tools} />
              : <span className="text-zinc-500 dark:text-zinc-400" role="img" title={missing} aria-label={missing}>—</span>}
            {row && track && <span className="ml-auto inline-flex shrink-0">{tools.listen(row)}</span>}
          </div>
        );
      })}
      <LineMessages rows={rows} plan={plan} />
    </li>
  );
}

export function ExportAlbumCard({ album, full, summary, dests, open, onToggle, tools }: {
  /** the lines to show, after filters */
  album: PreviewAlbum;
  /** the same album with all its lines, for the totals in the header */
  full: PreviewAlbum;
  summary?: AlbumSummary;
  dests: Destination[];
  open: boolean;
  onToggle: () => void;
  tools: LineTools;
}) {
  const t = useT();
  const { plan } = tools;
  const label = (d: Destination) => destLabel(d, plan.labels);
  const folders = new Map<string, Destination[]>();
  for (const d of dests) {
    const folder = album.folders[d];
    if (folder) folders.set(folder, [...(folders.get(folder) ?? []), d]);
  }
  const bodyId = `export-album-${album.id}`;
  return (
    <article className={`card overflow-hidden ${album.blocked ? "border-red-300 dark:border-red-900" : ""}`} data-testid="plan-album">
      <div className="flex items-center gap-2 pr-3">
        <h4 className="min-w-0 flex-1">
          <button type="button" aria-expanded={open} aria-controls={open ? bodyId : undefined} onClick={onToggle}
            className="flex w-full items-center gap-3 px-3 py-2 text-left -outline-offset-2 hover:bg-(--surface-raised)">
            <ChevronRight size={16} aria-hidden className={`shrink-0 text-zinc-500 transition-transform motion-reduce:transition-none ${open ? "rotate-90" : ""}`} />
            <span aria-hidden><Cover albumId={album.id} has={!!summary?.cover} size={128} px={44} /></span>
            <span className="min-w-0 space-y-0.5">
              <span className="block wrap-anywhere font-semibold">
                {summary ? albumTitle(summary) : plan.albums[album.id]}
                {summary?.artist && <span className="font-normal text-zinc-500 dark:text-zinc-400"> — {summary.artist}</span>}
              </span>
              <span className="flex flex-wrap gap-x-4 text-xs font-normal text-zinc-600 dark:text-zinc-400">
                {dests.map(d => {
                  const states = full.lines.flatMap(line => line.kind === "track" && line.cells[d] ? rowState(line.cells[d], plan.ok) : []);
                  const parts = chipStates.flatMap(s => {
                    const n = states.filter(state => state === s).length;
                    return n ? `${t(`preview.${s}`)} ${n}` : [];
                  });
                  return <span key={d} className="tabular-nums"><strong>{label(d)}</strong> {parts.join(" · ") || (states.length ? t("preview.pending") : "—")}</span>;
                })}
              </span>
            </span>
          </button>
        </h4>
        {album.blocked && <Link to="/album/$albumId" params={{ albumId: String(album.id) }} className="link shrink-0 text-xs">{t("export.openAlbum")}</Link>}
      </div>
      {open && (
        <div id={bodyId}>
          {folders.size > 0 && (
            <ul className="space-y-0.5 px-3 pb-2 text-xs text-zinc-600 dark:text-zinc-400">
              {[...folders].map(([folder, used]) => (
                <li key={folder} className="flex items-baseline gap-1.5">
                  <Folder size={12} aria-hidden className="shrink-0 self-center" />
                  {folders.size > 1 && <strong>{used.map(label).join(", ")}</strong>}
                  <PathText path={folder} />
                </li>
              ))}
            </ul>
          )}
          <div style={{ "--formats": dests.length } as CSSProperties}>
            <div className="export-line export-head bg-(--surface-raised) px-3 py-1 text-xs font-semibold text-zinc-600 dark:text-zinc-400" aria-hidden>
              <span>{t("common.track")}</span>
              {dests.map(d => <span className="wrap-anywhere px-2" key={d}>{label(d)}</span>)}
            </div>
            <ul className="divide-y divide-zinc-100 border-t border-zinc-100 dark:divide-zinc-800 dark:border-zinc-800">
              {album.lines.map((line, i) => {
                const before = album.lines[i - 1];
                const heading = line.kind === "track"
                  ? line.section !== (before?.section ?? "") && line.section
                  : before?.kind !== line.kind && (!before || before.kind === "track") && t("preview.otherFiles");
                return (
                  <Fragment key={line.key}>
                    {heading && <li className="wrap-anywhere bg-(--surface-raised) px-3 py-1 text-xs font-semibold text-zinc-600 dark:text-zinc-400">{heading}</li>}
                    <Line line={line} album={album} dests={dests} tools={tools} />
                  </Fragment>
                );
              })}
            </ul>
          </div>
        </div>
      )}
    </article>
  );
}
