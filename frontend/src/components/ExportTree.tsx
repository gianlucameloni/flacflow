import { useMemo } from "react";
import { destLabel, type Destination } from "../api/types";
import { useT } from "../i18n";
import { LineMessages, type LineTools, OutputStatus } from "./ExportLineParts";
import { baseName, type PreviewRow as Row } from "./exportPreviewModel";

type Folder = { folders: Map<string, Folder>; files: Row[] };
const folder = (): Folder => ({ folders: new Map(), files: [] });

function Branch({ node, tools }: { node: Folder; tools: LineTools }) {
  const t = useT();
  return <ul className="ml-1.5 border-l border-zinc-200 pl-3 dark:border-zinc-700">
    {[...node.folders].sort(([a], [b]) => a.localeCompare(b)).map(([name, child]) =>
      <li key={name}><details open>
        <summary className="wrap-anywhere py-0.5 font-medium">{name ? `${name}/` : t("preview.unavailable")}</summary>
        <Branch node={child} tools={tools} />
      </details></li>)}
    {[...node.files].sort((a, b) => a.path.localeCompare(b.path)).map(row => {
      const name = baseName(row.path || row.src_rel);
      return <li key={row.id} className="py-0.5" data-testid="tree-file">
        <div className="flex flex-wrap items-center gap-2">
          {row.kind === "track"
            ? <button type="button" className="wrap-anywhere text-left hover:underline" aria-expanded={tools.isOpen(row)} disabled={!tools.tagsAvailable}
                onClick={(e) => tools.onTags(row, e.currentTarget)}>{name}</button>
            : <span className="wrap-anywhere">{name}</span>}
          <OutputStatus row={row} tools={tools} />
          {row.kind === "track" && <span className="inline-flex">{tools.listen(row)}</span>}
        </div>
        <LineMessages rows={[row]} plan={tools.plan} />
      </li>;
    })}
  </ul>;
}

export function ExportTree({ rows, tools }: { rows: Row[]; tools: LineTools }) {
  const { plan } = tools;
  const roots = useMemo(() => {
    const roots = new Map<Destination, Folder>();
    for (const row of rows) {
      let parent = roots.get(row.destination) ?? folder();
      roots.set(row.destination, parent);
      for (const name of row.path ? row.path.split("/").slice(0, -1) : [""]) {
        const child = parent.folders.get(name) ?? folder();
        parent.folders.set(name, child);
        parent = child;
      }
      parent.files.push(row);
    }
    return roots;
  }, [rows]);
  return <div className="card space-y-2 p-3 text-sm" data-testid="export-tree">
    {plan.destinations.flatMap(dest => {
      const root = roots.get(dest);
      return root ? <details key={dest} open>
        <summary className="wrap-anywhere font-medium">{destLabel(dest, plan.labels)} · <code>{plan.bases[dest]}</code></summary>
        <Branch node={root} tools={tools} />
      </details> : [];
    })}
  </div>;
}
