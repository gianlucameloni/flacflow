import { type ReactNode, useMemo, useState } from "react";
import type { Destination, ExportPlan } from "../api/types";
import { destLabel } from "../api/types";
import { previewAction, type PreviewRow as Row } from "./exportPreviewModel";
import { useT } from "../i18n";
import { TRACK_TAGS_DRAWER_ID } from "./TrackTagsDrawer";
import { Button } from "./ui/Button";

const kinds = { track: "common.track", cover: "tools.cover", extra: "tools.extra", manifest: "tools.manifest",
  playlist: "tools.playlist", checksum: "tools.checksum", lrc: "tools.lrc" } as const;

type Folder = { folders: Map<string, Folder>; files: Row[]; total: number; blocked: number; replace: number };
const folder = (): Folder => ({ folders: new Map(), files: [], total: 0, blocked: 0, replace: 0 });

function count(node: Folder, row: Row) {
  node.total++;
  if (row.action === "blocked") node.blocked++;
  if (row.action === "replace") node.replace++;
}

function Branch({ node, select, ready }: { node: Folder; select: (id: number) => void; ready: boolean }) {
  const t = useT();
  return <ul className="border-l pl-3">
    {[...node.folders].sort(([a], [b]) => a.localeCompare(b)).map(([name, child]) =>
      <li key={name}><details>
        <summary className="cursor-pointer wrap-anywhere font-medium">
          {name ? name + "/" : t("preview.unavailable")} · {t("preview.folderTotal", { n: child.total })}
          {child.blocked > 0 && ` · ${t("preview.blocked")} ${child.blocked}`}
          {ready && child.replace > 0 && ` · ${t("preview.replace")} ${child.replace}`}
        </summary>
        <Branch node={child} select={select} ready={ready} />
      </details></li>)}
    {[...node.files].sort((a, b) => a.path.localeCompare(b.path)).map(r => <li key={r.id}>
      <button type="button" className="link break-all text-left" data-testid="tree-file" onClick={() => select(r.id)}>
        {r.path.split("/").at(-1) || r.src_rel}
      </button>{" "}
      <span className="text-xs">{ready || r.errors.length || !r.path ? previewAction(r, t) : r.exists && t("export.exists")}</span>
    </li>)}
  </ul>;
}

export function ExportTree({ rows, ready, plan, onTags, listen, tagsAvailable, tagsOpen }: {
  listen: (row: Row) => ReactNode;
  rows: Row[];
  ready: boolean;
  plan: ExportPlan;
  onTags: (row: Row, opener: HTMLButtonElement) => void;
  tagsAvailable: boolean;
  tagsOpen: (row: Row) => boolean;
}) {
  const t = useT();
  const [picked, setPicked] = useState<number | null>(null);
  const selected = rows.find(row => row.id === picked);
  const roots = useMemo(() => {
    const roots = new Map<Destination, Folder>();
    for (const row of rows) {
      const root = roots.get(row.destination) ?? folder();
      roots.set(row.destination, root);
      let parent = root;
      for (const name of row.path ? row.path.split("/").slice(0, -1) : [""]) {
        const child = parent.folders.get(name) ?? folder();
        parent.folders.set(name, child);
        count(child, row);
        parent = child;
      }
      parent.files.push(row);
    }
    return roots;
  }, [rows]);
  return <div className="grid gap-3 md:grid-cols-2" data-testid="export-tree">
    <div className="card max-h-[28rem] overflow-auto p-2 text-sm">
      {roots.size === 0 && t("export.noRows")}
      {[...roots].map(([dest, root]) => <details key={dest} open>
        <summary className="cursor-pointer break-all font-medium">{destLabel(dest, plan.labels)} · {plan.bases[dest]}</summary>
        <Branch node={root} select={setPicked} ready={ready} />
      </details>)}
    </div>
    {selected && <div className="card space-y-1 break-all p-3 text-sm" data-testid="tree-details">
      <strong>{t(kinds[selected.kind])}</strong>
      {selected.path ? <p><code>{plan.bases[selected.destination]}/{selected.path}</code></p> : <p>{t("export.noPath")}</p>}
      {ready && <p>{previewAction(selected, t)}</p>}
      <p>{plan.albums[selected.album_id]}</p>
      {(selected.kind === "track" || selected.kind === "extra") && <p>{t("common.source")} · {selected.src_rel}</p>}
      {selected.exists && <p>{t("export.exists")}</p>}
      {selected.shared && <p>{t("export.anotherDestinationAlready")}</p>}
      {[...selected.errors, ...selected.warnings].map((msg, i) => <p key={i}>{t.msg(msg)}</p>)}
      {selected.kind === "track" && listen(selected)}
      {selected.kind === "track" && (
        <Button
          size="sm"
          disabled={!tagsAvailable}
          aria-expanded={tagsOpen(selected)}
          aria-controls={tagsOpen(selected) ? TRACK_TAGS_DRAWER_ID : undefined}
          onClick={(e) => onTags(selected, e.currentTarget)}
        >
          {t("export.showDestinationTags")}
        </Button>
      )}
    </div>}
  </div>;
}
