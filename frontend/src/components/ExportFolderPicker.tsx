import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Folder } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { PathText } from "./ui/PathText";
import { useT } from "../i18n";

/** Modal folder picker limited to the allowed export or archive roots (with "new folder"). */
export function ExportFolderPicker({
  open,
  initial,
  title,
  kind = "export",
  onPick,
  onCancel,
}: {
  open: boolean;
  initial: string;
  title: string;
  /** which roots the picker is limited to: export, archive, or "check" (export and reference
   * roots, read-only), or "player" (existing export folders without links). */
  kind?: "export" | "archive" | "check" | "player";
  onPick: (path: string) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  useEffect(() => {
    if (open) {
      setPath(initial);
      setName("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const q = useQuery({
    queryKey: ["export-folders", kind, path],
    queryFn: () => api.exportFolders(path, kind),
    enabled: open,
    retry: false,
  });
  // an initial path that does not exist (yet) falls back to the list of the roots
  useEffect(() => {
    if (open && q.error && path !== "") setPath("");
  }, [open, q.error, path]);
  const create = useMutation({ meta: { inline: true },
    mutationFn: () => api.createExportFolder(path, name.trim(), kind === "archive" ? "archive" : "export"),
    onSuccess: (r) => {
      setName("");
      void qc.invalidateQueries({ queryKey: ["export-folders"] });
      setPath(r.path);
    },
  });
  const data = q.data;
  const atRoots = path === "";
  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onCancel}
      title={title}
      size="md"
      testId="folder-picker"
      footer={
        <>
          <Button onClick={onCancel}>{t("common.cancel")}</Button>
          <Button variant="primary" disabled={atRoots || !data || !!data.blocked} onClick={() => data && onPick(data.path)}>
            {t("export.chooseThisFolder")}
          </Button>
        </>
      }
    >
      <p className="break-all font-mono text-xs text-zinc-500 dark:text-zinc-400" data-testid="picker-path">
        {atRoots ? (kind === "archive" ? t("export.allowedArchiveRoots") : kind === "check" ? t("export.exportAndReference") : t("export.allowedExportRoots")) : data?.path ?? path}
      </p>
      {q.error && path === "" && <p className="text-sm text-red-700 dark:text-red-400">{q.error.message}</p>}
      <ul className="max-h-64 divide-y divide-zinc-100 overflow-auto rounded-control border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {!atRoots && (
          <li>
            <button
              className="w-full px-3 py-1.5 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/60"
              onClick={() => setPath(data?.parent ?? "")}
            >
              <ArrowUp size={14} aria-hidden className="mr-1 inline" /> {data?.is_root ? t("common.allRoots") : t("common.upOneLevel")}
            </button>
          </li>
        )}
        {(data?.entries ?? []).map((e) => (
          <li key={e.path}>
            <button
              className="flex w-full items-start gap-1.5 px-3 py-1.5 text-left text-sm hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-zinc-800/60"
              disabled={!!e.blocked}
              title={t.msg(e.blocked)}
              onClick={() => setPath(e.path)}
            >
              <Folder size={14} aria-hidden className="mt-0.5 shrink-0" />
              {e.is_root ? <PathText path={e.name} /> : <span className="min-w-0 wrap-anywhere">{e.name}</span>}
              {e.blocked && <span className="ml-auto shrink-0 text-xs text-red-700 dark:text-red-400">{t("export.notUsable")}</span>}
            </button>
          </li>
        ))}
        {data && data.entries.length === 0 && <li className="px-3 py-2 text-sm text-zinc-500 dark:text-zinc-400">{t("common.noSubfolders")}</li>}
      </ul>
      {!atRoots && (kind === "export" || kind === "archive") && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate();
          }}
        >
          <input className="input" placeholder={t("export.newFolder")} aria-label={t("export.newFolderName")} value={name} onChange={(e) => setName(e.target.value)} />
          <Button type="submit" disabled={!name.trim() || create.isPending}>
            {t("export.create")}
          </Button>
        </form>
      )}
      {create.error && <p className="text-sm text-red-700 dark:text-red-400">{create.error.message}</p>}
      {data?.blocked && <p className="text-sm text-red-700 dark:text-red-400">{t.msg(data.blocked)}</p>}
    </Dialog>
  );
}
