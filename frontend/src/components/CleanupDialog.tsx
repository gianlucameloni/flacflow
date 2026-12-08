import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Archive, ArrowRight, Info } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CleanupReport } from "../api/types";
import { fmtSize } from "../lib";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { usePersistentState } from "../hooks/usePersistentState";
import { markWorkspaceClosed, WORKSPACE_KEYS } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT } from "../i18n";

type Mode = "keep" | "archive" | "delete";
const LABEL = labelMap<Mode>("cleanupMode");

/** Settings remembers its last tab: land on «Generali», where the archive folder is chosen. */
function openGeneralSettings() {
  try {
    localStorage.setItem("flacflow.settingsTab", JSON.stringify("general"));
  } catch {
    /* ignore */
  }
}

export function CleanupDialog({
  runId,
  open,
  onClose,
  onDone,
}: {
  runId: number;
  open: boolean;
  onClose: () => void;
  onDone: (r: CleanupReport) => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [mode, setMode] = useState<Mode>("keep");
  // the last mode the user ran (null = never; «delete» is never remembered): offered again when it still applies (UX review 2, F)
  const [lastMode, setLastMode] = usePersistentState<Mode | null>("flacflow.cleanupMode", null);
  const [confirm, setConfirm] = useState("");
  const [includeUnverified, setIncludeUnverified] = useState(false);
  const [allowNoFlac, setAllowNoFlac] = useState(false);
  const [defaulted, setDefaulted] = useState(false);
  useEffect(() => {
    if (open) {
      setDefaulted(false);
      setMode("keep");
      setConfirm("");
      setIncludeUnverified(false);
      setAllowNoFlac(false);
    }
  }, [open]);
  const preview = useQuery({
    queryKey: ["cleanup-preview", runId, includeUnverified],
    queryFn: () => api.cleanupPreview(runId, includeUnverified),
    enabled: open,
  });
  const p = preview.data;
  // the last mode is preselected when it still applies; the first time, archive when an archive folder exists (DESIGN 12.7)
  useEffect(() => {
    if (open && p && !defaulted) {
      setDefaulted(true);
      const ok = (m: Mode) => (m === "archive" ? p.archive.allowed : true);
      const want: Mode = lastMode !== null && ok(lastMode) ? lastMode : p.archive.allowed ? "archive" : "keep";
      setMode(want);
    }
  }, [open, p, defaulted, lastMode]);
  const run = useMutation({
    mutationFn: () =>
      api.cleanup(runId, mode, {
        confirm_count: mode === "delete" ? Number(confirm) : undefined,
        include_unverified: includeUnverified,
        allow_delete_without_flac: allowNoFlac,
      }),
    onSuccess: (r) => {
      if (mode !== "delete") setLastMode(mode); // never preselect the destructive choice
      // the run (and its cleanup preview) may be gone with the workspace: do not ask for them again
      if (r.workspace_closed) markWorkspaceClosed(qc);
      void qc.invalidateQueries({ predicate: (q) => !(r.workspace_closed && [...WORKSPACE_KEYS, "export-run"].includes(String(q.queryKey[0]))) && q.queryKey[0] !== "cleanup-preview" });
      onDone(r);
    },
    onError: (e) => toast(e instanceof Error ? e.message : String(e), "error"),
  });
  const needNoFlacOk = mode === "delete" && p !== undefined && !p.has_flac;
  const confirmOk =
    mode !== "delete" || (p !== undefined && confirm.trim() === String(p.file_count) && (!needNoFlacOk || allowNoFlac));
  const nothing =
    !p || (mode === "keep" ? p.keep_album_count === 0 : mode === "archive" ? !p.archive.allowed : p.album_ids.length === 0);
  const opt = (v: Mode, title: string, desc: React.ReactNode, disabled = false) => (
    <label
      className={`flex gap-3 rounded-md border p-3 text-sm ${disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"} ${
        mode === v
          ? v === "delete"
            ? "border-red-500 bg-red-50 dark:border-red-700 dark:bg-red-950/40"
            : "border-indigo-500 bg-indigo-50 dark:border-indigo-500 dark:bg-indigo-950/40"
          : "border-zinc-200 dark:border-zinc-700"
      }`}
    >
      <input type="radio" name="cleanup-mode" checked={mode === v} disabled={disabled} onChange={() => setMode(v)} />
      <span>
        <span className="block font-medium">{title}</span>
        <span className="text-zinc-500 dark:text-zinc-400">{desc}</span>
      </span>
    </label>
  );
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("export.cleanUpWorkspace")}
      subtitle={t("export.afterTheExport")}
      size="md"
      busy={run.isPending}
      testId="cleanup-dialog"
      footer={
        <>
          <Button onClick={onClose} disabled={run.isPending}>
            {t("common.cancel")}
          </Button>
          <Button variant={mode === "delete" ? "danger" : "primary"} disabled={nothing || !confirmOk || run.isPending} onClick={() => run.mutate()}>
            {LABEL[mode]}
          </Button>
        </>
      }
    >
      {!p ? (
        <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400"><Spinner /> {t("common.loading")}</p>
      ) : (
        <>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            {mode === "keep"
              ? t("export.keepAlbumsMessage", { n: p.keep_album_count })
              : mode === "archive"
                ? t("export.archiveAlbumsMessage", { albums: t("count.album", { n: p.archive.album_ids.length }), tracks: t("count.track", { n: p.archive.track_count }) })
                : t("export.deleteAlbumsMessage", { albums: t("count.album", { n: p.album_ids.length }), tracks: t("count.track", { n: p.track_count }) })}
          </p>
          {p.zip && (
            <div className="rounded-md border border-sky-300 bg-sky-50 p-2 text-xs dark:border-sky-800 dark:bg-sky-950/40" data-testid="cleanup-zip">
              <div className="font-medium">
                <Archive size={13} aria-hidden className="mr-1 inline" />{" "}
                {t.rich("export.sourceIsZip", { path: <span className="break-all font-mono">{p.zip.rel}</span>, size: fmtSize(p.zip.size) })}
              </div>
              <p className="mt-1">
                {t.rich("export.zipExplain", {
                  archive: LABEL.archive,
                  delete: LABEL.delete,
                  zip: <strong>{t("common.zip")}</strong>,
                  files: t("export.filesInsideN", { n: p.zip.inner_files }),
                  albums: p.zip.albums,
                })}
              </p>
              {p.zip.reason && <p className="mt-1 font-medium text-amber-700 dark:text-amber-400" data-testid="cleanup-zip-reason">{t.msg(p.zip.reason)}</p>}
            </div>
          )}
          {p.blocked.length > 0 && (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-blocked">
              <div className="font-medium">{t("export.notTouchedBy", { mode: LABEL[mode === "keep" ? "delete" : mode] })}</div>
              <ul className="list-disc pl-4">
                {p.blocked.map((b) => (
                  <li key={b.album_id}>
                    {b.name}: {t.msg(b.reason)}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {p.unverified.length > 0 && (
            <div className="rounded-md border border-sky-300 bg-sky-50 p-2 text-xs dark:border-sky-800 dark:bg-sky-950/40" data-testid="cleanup-unverified">
              <ul className="space-y-0.5">
                {p.unverified.map((u) => (
                  <li key={u.album_id} className="flex items-start gap-1">
                    <Info size={13} aria-hidden className="mt-0.5 shrink-0" /> {t("export.skippedAtDestination", { name: u.name })}
                  </li>
                ))}
              </ul>
              <label className="mt-1 flex items-center gap-2">
                <input type="checkbox" checked={includeUnverified} onChange={(e) => setIncludeUnverified(e.target.checked)} />
                {t("export.includeTheseAlbums")}
              </label>
            </div>
          )}
          {p.errors.map((e, i) => (
            <p key={i} className="text-sm text-red-700 dark:text-red-400">
              {t.msg(e)}
            </p>
          ))}
          <div className="space-y-2">
            {opt("keep", LABEL.keep, t("export.theAlbumsAre"))}
            {opt(
              "archive",
              LABEL.archive,
              p.archive.configured ? (
                <>
                  {t.rich(p.zip ? "export.archiveDescZip" : "export.archiveDescFolders", { dir: <span className="break-all font-mono">{p.archive.archive_dir}</span> })}
                  {p.archive.error && <span className="block text-red-700 dark:text-red-400">{t.msg(p.archive.error)}</span>}
                  {!p.archive.allowed && !p.archive.error && <span className="block">{t("export.notAvailableNo")}</span>}
                </>
              ) : (
                <>
                  {t("export.notAvailableReason", { reason: p.archive.roots_configured ? t("export.noArchiveFolder") : t("export.noArchiveRoot") })}{" "}
                  <Link to="/settings" className="link" onClick={openGeneralSettings} data-testid="cleanup-archive-settings">
                    {t("export.settingsGeneral")}
                  </Link>
                </>
              ),
              !p.archive.allowed,
            )}
            {opt(
              "delete",
              LABEL.delete,
              p.delete_allowed
                ? p.zip
                  ? t("export.permanentlyDeletesThe")
                  : t("export.permanentlyDeletesTheSourceFiles")
                : t("export.notAvailableNoAlbumCan"),
              !p.delete_allowed,
            )}
          </div>
          {p.forced_albums.length > 0 && (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="cleanup-forced">
              <div className="font-medium">
                {t("export.albumsWithForced")}
              </div>
              <ul className="list-disc pl-4">
                {p.forced_albums.map((f) => (
                  <li key={f.album_id}>{f.name}</li>
                ))}
              </ul>
            </div>
          )}
          {mode === "archive" && p.archive.allowed && (
            <div className="space-y-1 rounded-md bg-zinc-100 p-2 text-xs dark:bg-zinc-800" data-testid="cleanup-detail">
              <div className="font-medium">{t("export.destinationN", { n: p.archive.moves.length })}</div>
              <ul className="max-h-60 space-y-1.5 overflow-auto" data-testid="archive-moves">
                {p.archive.moves.map((m) => (
                  <li key={m.from} className="min-w-0">
                    <div className="grid grid-cols-[1rem_minmax(0,1fr)] items-center gap-x-1">
                      <span aria-hidden />
                      <span className="truncate font-mono" title={m.from}>{m.from}</span>
                      <ArrowRight size={12} aria-label={t("export.movedTo")} className="text-zinc-500 dark:text-zinc-400" />
                      <span className="truncate font-mono text-indigo-700 dark:text-indigo-300" title={m.to}>
                        {p.archive.archive_dir && m.to.startsWith(p.archive.archive_dir) ? `…${m.to.slice(p.archive.archive_dir.length)}` : m.to}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
              {p.archive.left.length > 0 && (
                <div className="text-amber-700 dark:text-amber-400">
                  {t.rich("export.leftUnexported", { n: p.archive.left.length, list: <span className="font-mono">{p.archive.left.join(", ")}</span> })}
                </div>
              )}
              {p.archive.extra_files.length > 0 && (
                <div data-testid="cleanup-extra">
                  {t.rich("export.extraArchived", { list: <span className="font-mono">{p.archive.extra_files.join(", ")}</span> })}
                  {p.archive.extra_files_more > 0 && ` +${p.archive.extra_files_more}`}
                </div>
              )}
              <div>
                {t.rich("export.filesInvolvedArchive", { n: <strong>{p.archive.file_count}</strong> })}
              </div>
            </div>
          )}
          {mode === "delete" && (
            <div className="rounded-md bg-zinc-100 p-2 text-xs dark:bg-zinc-800" data-testid="cleanup-detail">
              {p.whole_folders.length > 0 && (
                <div>
                  {t.rich("export.wholeFolders", { n: p.whole_folders.length, list: <span className="font-mono">{p.whole_folders.join(", ")}</span> })}
                </div>
              )}
              {p.files.length > 0 && <div>{t("export.singleFiles", { n: p.files.length })}</div>}
              {p.left.length > 0 && (
                <div className="text-amber-700 dark:text-amber-400">
                  {t.rich("export.leftUnexported", { n: p.left.length, list: <span className="font-mono">{p.left.join(", ")}</span> })}
                </div>
              )}
              {p.extra_files.length > 0 && (
                <div data-testid="cleanup-extra">
                  {t.rich("export.extraDeleted", { list: <span className="font-mono">{p.extra_files.join(", ")}</span> })}
                  {p.extra_files_more > 0 && ` +${p.extra_files_more}`}
                </div>
              )}
              <div>
                {t("export.filesInvolved")} <strong>{p.file_count}</strong>
              </div>
            </div>
          )}
          {mode === "delete" && (
            <div className="rounded-md border border-red-300 bg-red-50 p-3 text-sm dark:border-red-900 dark:bg-red-950/40">
              <label className="block">
                {t.rich("export.confirmTypeNumber", { n: <strong>{p.file_count}</strong> })}
                <input
                  className="input mt-1 block w-32 !border-red-300 dark:!border-red-800"
                  inputMode="numeric"
                  value={confirm}
                  aria-label={t("export.numberOfFiles")}
                  onChange={(e) => setConfirm(e.target.value)}
                />
              </label>
              {!p.has_flac && (
                <label className="mt-3 flex items-start gap-2" data-testid="cleanup-noflac">
                  <input type="checkbox" checked={allowNoFlac} onChange={(e) => setAllowNoFlac(e.target.checked)} className="mt-1" />
                  <span className="font-medium text-red-700 dark:text-red-400">
                    {t("export.thisExportContains")}
                  </span>
                </label>
              )}
            </div>
          )}
        </>
      )}
    </Dialog>
  );
}
