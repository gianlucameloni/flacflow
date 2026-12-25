import { useQuery } from "@tanstack/react-query";
import { ArrowUp, Folder } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { useT } from "../i18n";

/** Modal picker for a folder of the source (read-only browsing); gives the path relative to the source root. */
export function SourceFolderPicker({
  open,
  initial,
  title,
  onPick,
  onCancel,
}: {
  open: boolean;
  /** folder relative to the source root to start from ("" = the source itself) */
  initial: string;
  title: string;
  onPick: (path: string) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [path, setPath] = useState("");
  useEffect(() => {
    if (open) setPath(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const q = useQuery({ queryKey: ["browse", path], queryFn: () => api.browse(path), enabled: open, retry: false });
  // a stored path that no longer exists falls back to the source root
  useEffect(() => {
    if (open && q.error && path !== "") setPath("");
  }, [open, q.error, path]);
  const data = q.data;
  const folders = (data?.entries ?? []).filter((e) => e.kind === "folder");
  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onCancel}
      title={title}
      size="md"
      testId="source-folder-picker"
      footer={
        <>
          <Button onClick={onCancel}>{t("common.cancel")}</Button>
          <Button variant="primary" disabled={path === "" || !data} onClick={() => data && onPick(data.path)} data-testid="source-picker-choose">
            {t("export.chooseThisFolder")}
          </Button>
        </>
      }
    >
      <p className="break-all font-mono text-xs text-zinc-500 dark:text-zinc-400" data-testid="source-picker-path">
        {t("common.source")}
        {path ? `/${path}` : ""}
      </p>
      <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-control border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {path !== "" && (
          <li>
            <button className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60" onClick={() => setPath(data?.parent ?? "")}>
              <ArrowUp size={14} aria-hidden className="mr-1 inline" /> {t("common.upOneLevel")}
            </button>
          </li>
        )}
        {folders.map((e) => (
          <li key={e.path}>
            <button className="flex w-full items-start gap-1.5 px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60" onClick={() => setPath(e.path)} data-testid="source-picker-entry">
              <Folder size={14} aria-hidden className="mt-0.5 shrink-0" /> <span className="min-w-0 wrap-anywhere">{e.name}</span>
            </button>
          </li>
        ))}
        {data && folders.length === 0 && <li className="px-3 py-2 text-sm text-zinc-500 dark:text-zinc-400">{t("common.noSubfolders")}</li>}
      </ul>
      {q.error && path === "" && <p className="text-sm text-red-700 dark:text-red-400">{q.error.message}</p>}
    </Dialog>
  );
}
