import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowUp, Folder } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "../api/client";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { FirstExportGuide } from "../components/FirstExportGuide";
import { PurchaseList } from "../components/PurchaseList";
import { fmtSize } from "../lib";
import { useT } from "../i18n";

export function FolderBrowser() {
  const t = useT();
  const [path, setPath] = useState("");
  const qc = useQueryClient();
  const browse = useQuery({ queryKey: ["browse", path], queryFn: () => api.browse(path) });
  const open = useMutation({ meta: { inline: true },
    mutationFn: (p: string) => api.openWorkspace(p),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspace"] }),
  });

  // all supported source formats are counted, not only FLAC; "+" when the scan hit its cap
  const audioCount = (n: number, capped: boolean) => (capped ? `${n}+ ${t("workspace.audioFilesCapped")}` : t("tools.audioFilesN", { n }));
  const crumbs = path ? path.split("/") : [];
  const data = browse.data;
  // Show new purchases first and open the source browser below them by default.
  const [browseOpen, setBrowseOpen] = useState<boolean | null>(null);
  const browseSummary = useRef<HTMLElement>(null);
  const browseShown = browseOpen ?? true; // open from the start, also next to new purchases

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("common.workspace")}
        subtitle={t("workspace.chooseASubfolder")}
      />

      <PurchaseList />
      <FirstExportGuide onBrowse={() => {
        setBrowseOpen(true);
        browseSummary.current?.focus();
      }} />

      <details open={browseShown} onToggle={(e) => setBrowseOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid="browse-source">
      <summary ref={browseSummary} className="mb-2 cursor-pointer text-sm font-medium text-zinc-700 dark:text-zinc-300">{t("purchases.browseSource")}</summary>
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-1 border-b border-zinc-200 px-4 py-2 text-sm dark:border-zinc-800">
          <button className="rounded px-1.5 py-0.5 font-medium hover:bg-zinc-100 dark:hover:bg-zinc-800" onClick={() => setPath("")}>
            {t("common.source")}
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
              variant={path === "" ? "secondary" : "primary"}
              disabled={open.isPending || !data || (data.entries.length === 0 && data.direct_flac_count === 0)}
              onClick={() => open.mutate(path)}
            >
              {t("common.openAsWorkspace")}
            </Button>
          </div>
        </div>

        {browse.isLoading && (
          <p className="flex items-center gap-2 p-4 text-sm text-zinc-500 dark:text-zinc-400">
            <Spinner /> {t("common.loading")}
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
                  <ArrowUp size={14} aria-hidden /> {t("common.upOneLevel")}
                </button>
              </li>
            )}
            {data.direct_flac_count > 0 && (
              <li className="px-4 py-2 text-sm text-zinc-500 dark:text-zinc-400">
                {t("workspace.folderDirectFlac", { n: data.direct_flac_count })}
              </li>
            )}
            {data.entries.length === 0 && (
              <li className="px-4 py-6 text-center text-sm text-zinc-500 dark:text-zinc-400">{t("common.noSubfolders")}</li>
            )}
            {data.entries.map((e) =>
              e.kind === "cue" ? (
                <li key={e.path} className="flex items-center justify-between gap-2 px-4 py-1.5" data-testid="cue-entry">
                  <div className="flex min-w-0 items-center gap-2 text-sm">
                    <span className="break-all font-medium">{e.name}</span>
                    <Badge tone="info">{t("cue.label")}</Badge>
                  </div>
                  <Button disabled={open.isPending} onClick={() => open.mutate(e.path)}>
                    {t("cue.open")}
                  </Button>
                </li>
              ) : e.kind === "zip" ? (
                <li key={e.path} className="flex items-center gap-2 px-4 py-1.5 hover:bg-zinc-50 dark:hover:bg-zinc-800/60" data-testid="zip-entry">
                  <div className="flex flex-1 flex-wrap items-center gap-2 py-1 text-sm">
                    <Archive size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
                    <span className="font-medium">{e.name}</span>
                    <Badge tone="info">{t("common.zip")}</Badge>
                    {e.error ? (
                      <Badge tone="error" title={t.msg(e.error)}>
                        {t("workspace.notReadable")}
                      </Badge>
                    ) : (
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {e.flac_count}
                        {e.capped ? "+" : ""} FLAC · {fmtSize(e.size ?? 0)}
                      </span>
                    )}
                  </div>
                  <Button disabled={open.isPending || e.flac_count === 0} onClick={() => open.mutate(e.path)}>
                    {t("common.openAsWorkspace")}
                  </Button>
                </li>
              ) : (
              <li key={e.path} className="flex items-center gap-2 px-4 py-1.5 hover:bg-zinc-50 dark:hover:bg-zinc-800/60">
                <button className="flex flex-1 items-center gap-2 py-1 text-left text-sm" onClick={() => setPath(e.path)}>
                  <Folder size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
                  <span className="font-medium">{e.name}</span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    {audioCount(e.flac_count, e.capped)}
                  </span>
                </button>
                <Button disabled={open.isPending || e.flac_count === 0} onClick={() => open.mutate(e.path)}>
                  {t("common.openAsWorkspace")}
                </Button>
              </li>
              ),
            )}
          </ul>
        )}
      </div>
      </details>
    </div>
  );
}
