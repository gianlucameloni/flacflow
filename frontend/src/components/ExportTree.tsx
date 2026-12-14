import { type ReactNode, useMemo, useState } from "react";
import type { Destination, ExportPlan } from "../api/types";
import { destLabel } from "../api/types";
import { useT, type MsgText } from "../i18n";
import { TRACK_TAGS_DRAWER_ID } from "./TrackTagsDrawer";
import { Button } from "./ui/Button";

const kinds = { track: "common.track", cover: "tools.cover", extra: "tools.extra", manifest: "tools.manifest",
  playlist: "tools.playlist", checksum: "tools.checksum", lrc: "tools.lrc" } as const;

type Row = { kind: keyof typeof kinds; destination: Destination; path: string; track_id: number; src_rel: string;
  exists: boolean; shared: boolean; errors: MsgText[]; warnings: MsgText[]; album_id: number;
  duration?: number; channels?: number; audition_encoded?: boolean };
type Folder = { folders: Map<string, Folder>; files: Row[] };
const folder = (): Folder => ({ folders: new Map(), files: [] });

function Branch({ node, select }: { node: Folder; select: (r: Row) => void }) {
  return <ul className="border-l pl-4">
    {[...node.folders].sort(([a], [b]) => a.localeCompare(b)).map(([name, child]) =>
      <li key={name}><details><summary className="cursor-pointer font-medium">{name}/</summary><Branch node={child} select={select} /></details></li>)}
    {[...node.files].sort((a, b) => a.path.localeCompare(b.path)).map((r, i) => <li key={i}>
      <button type="button" className="link break-all text-left" data-testid="tree-file" onClick={() => select(r)}>{r.path.split("/").at(-1)}</button>
    </li>)}
  </ul>;
}

export function ExportTree({ rows, plan, onTags, listen, tagsAvailable, tagsOpen }: {
  listen: (row: Row) => ReactNode;
  rows: Row[];
  plan: ExportPlan;
  onTags: (row: Row, opener: HTMLButtonElement) => void;
  tagsAvailable: boolean;
  tagsOpen: (row: Row) => boolean;
}) {
  const t = useT();
  const [picked, setPicked] = useState<Row | null>(null);
  const selected = picked && rows.find(r => r.destination === picked.destination && r.path === picked.path && r.track_id === picked.track_id);
  const roots = useMemo(() => {
    const roots = new Map<Destination, Folder>();
    for (const row of rows) {
      if (!row.path) continue;
      const root = roots.get(row.destination) ?? folder();
      roots.set(row.destination, root);
      let parent = root;
      for (const name of row.path.split("/").slice(0, -1)) {
        const child = parent.folders.get(name) ?? folder();
        parent.folders.set(name, child);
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
        <Branch node={root} select={setPicked} />
      </details>)}
    </div>
    {selected && <div className="card space-y-1 break-all p-3 text-sm" data-testid="tree-details">
      <strong>{t(kinds[selected.kind])}</strong>
      <p><code>{plan.bases[selected.destination]}/{selected.path}</code></p>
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
