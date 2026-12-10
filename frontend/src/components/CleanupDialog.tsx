import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Archive, ArrowRight, Folder, Info } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { ArchiveGroup, ArchiveGroupChoice, ArchiveKeepFrom, CleanupReport, ConflictPolicy } from "../api/types";
import { fmtSize } from "../lib";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { Spinner } from "./ui/Spinner";
import { usePersistentState } from "../hooks/usePersistentState";
import { markWorkspaceClosed, WORKSPACE_KEYS } from "../hooks/useWorkspaceLoaded";
import { labelMap, useT } from "../i18n";

type Mode = "keep" | "archive" | "delete";
const LABEL = labelMap<Mode>("cleanupMode");
const KEEP_FROM = labelMap<ArchiveKeepFrom>("archiveKeep");
const KEEP_FROM_ORDER: ArchiveKeepFrom[] = ["source_root", "rule_folder", "album"];
const CONFLICTS_SHOWN = 8;
type GroupChange = Omit<ArchiveGroupChoice, "id">;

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
  // what the user changed for this run in the archive preview (DESIGN 18.6): by group id
  const [changes, setChanges] = useState<Record<string, GroupChange>>({});
  const [policy, setPolicy] = useState<ConflictPolicy>("keep_both");
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [pickingGroup, setPickingGroup] = useState<ArchiveGroup | null>(null);
  useEffect(() => {
    if (open) {
      setDefaulted(false);
      setMode("keep");
      setConfirm("");
      setIncludeUnverified(false);
      setAllowNoFlac(false);
      setChanges({});
      setPolicy("keep_both");
      setConfirmOverwrite(false);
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
  const choiceList = useMemo<ArchiveGroupChoice[]>(
    () => Object.entries(changes).filter(([, c]) => Object.keys(c).length > 0).map(([id, c]) => ({ id, ...c })),
    [changes],
  );
  // the plan for this run: groups by rule, destinations, conflicts and the token the run must present
  const archiveQ = useQuery({
    queryKey: ["cleanup-preview", "archive", runId, includeUnverified, JSON.stringify(choiceList)],
    queryFn: () => api.archivePreview(runId, includeUnverified, choiceList),
    enabled: open && mode === "archive" && !!p?.archive.allowed,
    placeholderData: keepPreviousData,
  });
  const ap = archiveQ.data;
  const archiveReady = !!ap && !archiveQ.isFetching && !archiveQ.isPlaceholderData && ap.groups.every((g) => g.do_not_move || !g.error);
  const needOverwriteOk = !!ap && ap.conflict_count > 0 && policy === "overwrite" && !confirmOverwrite;
  const change = (g: ArchiveGroup, c: GroupChange) => setChanges((cur) => ({ ...cur, [g.id]: { ...cur[g.id], ...c } }));
  const run = useMutation({
    mutationFn: () =>
      api.cleanup(runId, mode, {
        confirm_count: mode === "delete" ? Number(confirm) : undefined,
        include_unverified: includeUnverified,
        allow_delete_without_flac: allowNoFlac,
        archive:
          mode === "archive" && ap
            ? { groups: choiceList, policy, confirm_overwrite: policy === "overwrite" && confirmOverwrite, token: ap.token }
            : undefined,
      }),
    onSuccess: (r) => {
      if (mode !== "delete") setLastMode(mode); // never preselect the destructive choice
      // the run (and its cleanup preview) may be gone with the workspace: do not ask for them again
      if (r.workspace_closed) markWorkspaceClosed(qc);
      void qc.invalidateQueries({ predicate: (q) => !(r.workspace_closed && [...WORKSPACE_KEYS, "export-run"].includes(String(q.queryKey[0]))) && q.queryKey[0] !== "cleanup-preview" });
      onDone(r);
    },
    onError: (e) => {
      toast(e instanceof Error ? e.message : String(e), "error");
      if (mode === "archive") void archiveQ.refetch(); // a stale preview is replaced by the current one
    },
  });
  const needNoFlacOk = mode === "delete" && p !== undefined && !p.has_flac;
  const confirmOk =
    mode !== "delete" || (p !== undefined && confirm.trim() === String(p.file_count) && (!needNoFlacOk || allowNoFlac));
  const nothing =
    !p ||
    (mode === "keep"
      ? p.keep_album_count === 0
      : mode === "archive"
        ? !p.archive.allowed || !archiveReady || needOverwriteOk
        : p.album_ids.length === 0);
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
                  {t(p.zip ? "export.archiveDescZip" : "export.archiveDescFolders")}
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
            <div className="space-y-2" data-testid="cleanup-detail">
              {!ap && (
                <p className="flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400"><Spinner /> {t("archive.updating")}</p>
              )}
              {archiveQ.error && <p className="text-sm text-red-700 dark:text-red-400">{archiveQ.error.message}</p>}
              <ul className="space-y-2" data-testid="archive-groups">
                {(ap?.groups ?? []).map((g) => (
                  <ArchiveGroupCard
                    key={g.id}
                    g={g}
                    onChange={(c) => change(g, c)}
                    onPick={() => setPickingGroup(g)}
                    onReset={() => setChanges((cur) => ({ ...cur, [g.id]: { ...cur[g.id], destination: null } }))}
                  />
                ))}
              </ul>
              {ap && ap.conflict_count > 0 && (
                <div className="space-y-1 rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40" data-testid="archive-conflicts">
                  <div className="font-medium">{t("archive.conflictsTitle", { n: ap.conflict_count })}</div>
                  <ul className="space-y-0.5">
                    {ap.conflicts.slice(0, CONFLICTS_SHOWN).map((c) => (
                      <li key={c.to} className="min-w-0">
                        <span className="break-all font-mono" title={c.from}>{c.from}</span>
                        <ArrowRight size={12} aria-hidden className="mx-1 inline" />
                        <span className="break-all font-mono">{c.to}</span>
                        {c.kind === "type" && <span className="ml-1">({t("archive.conflictType")})</span>}
                      </li>
                    ))}
                  </ul>
                  {ap.conflict_count > CONFLICTS_SHOWN && <div>{t("archive.moreConflicts", { n: ap.conflict_count - CONFLICTS_SHOWN })}</div>}
                  <p>{t("archive.conflictsHelp")}</p>
                  <div className="space-y-1" role="radiogroup">
                    {(["keep_both", "skip", "overwrite"] as const).map((v) => (
                      <label key={v} className="flex items-start gap-2">
                        <input type="radio" name="archive-policy" className="mt-0.5" checked={policy === v} onChange={() => setPolicy(v)} data-testid={`archive-policy-${v}`} />
                        <span>{v === "keep_both" ? t("archive.policyKeepBoth") : v === "skip" ? t("archive.policySkip") : t("archive.policyOverwrite")}</span>
                      </label>
                    ))}
                  </div>
                  {policy === "overwrite" && (
                    <label className="flex items-start gap-2 font-medium text-red-700 dark:text-red-400" data-testid="archive-confirm-overwrite">
                      <input type="checkbox" className="mt-0.5" checked={confirmOverwrite} onChange={(e) => setConfirmOverwrite(e.target.checked)} />
                      {t("archive.confirmOverwrite")}
                    </label>
                  )}
                </div>
              )}
              <div className="space-y-1 rounded-md bg-zinc-100 p-2 text-xs dark:bg-zinc-800">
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
      <ExportFolderPicker
        open={pickingGroup !== null}
        kind="archive"
        initial={pickingGroup?.destination ?? ""}
        title={t("archive.destination")}
        onCancel={() => setPickingGroup(null)}
        onPick={(path) => {
          if (pickingGroup) change(pickingGroup, { destination: path });
          setPickingGroup(null);
        }}
      />
    </Dialog>
  );
}

/** One group of the archive preview: the albums an archive rule (or the default) applies to, where they go
 * in this run (editable), how much of their path is kept and an example of the result. */
function ArchiveGroupCard({ g, onChange, onPick, onReset }: { g: ArchiveGroup; onChange: (c: GroupChange) => void; onPick: () => void; onReset: () => void }) {
  const t = useT();
  const edited = g.destination !== g.default_destination;
  return (
    <li className="space-y-1.5 rounded-md border border-zinc-200 p-2 text-xs dark:border-zinc-700" data-testid="archive-group" data-group-id={g.id}>
      <div className="font-medium">{g.rule ? t("archive.ruleGroup", { source: g.rule.source }) : t("archive.defaultGroup")}</div>
      <div className="text-zinc-600 dark:text-zinc-400">{t("archive.groupAlbums", { list: g.albums.join(", ") })}</div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={g.do_not_move} onChange={(e) => onChange({ do_not_move: e.target.checked })} data-testid="archive-do-not-move" />
        <span>{t("archive.doNotMove")}</span>
      </label>
      {g.do_not_move ? (
        <p className="text-zinc-500 dark:text-zinc-400">{t("archive.doNotMoveNote")}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{t("archive.destination")}</span>
            <span className="min-w-0 flex-1 break-all font-mono" data-testid="archive-group-destination">{g.destination || "—"}</span>
            <Button size="sm" icon={Folder} onClick={onPick} data-testid="archive-group-pick">
              {t("common.browse")}
            </Button>
            {edited && g.rule && (
              <Button size="sm" onClick={onReset}>
                {t("archive.resetDestination")}
              </Button>
            )}
          </div>
          <label className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{t("archive.keepFrom")}</span>
            <select className="select w-auto" value={g.keep_from} onChange={(e) => onChange({ keep_from: e.target.value as ArchiveKeepFrom })} data-testid="archive-keep-from">
              {KEEP_FROM_ORDER.map((k) => (
                <option key={k} value={k}>
                  {KEEP_FROM[k]}
                </option>
              ))}
            </select>
          </label>
          {g.error ? (
            <p className="text-red-700 dark:text-red-400" data-testid="archive-group-error">{t("archive.groupError", { error: t.msg(g.error) })}</p>
          ) : (
            g.example?.to && (
              <div className="min-w-0" data-testid="archive-example">
                <span className="font-medium">{t("archive.example")}</span>: <span className="break-all font-mono">{g.example.from}</span>
                <ArrowRight size={12} aria-label={t("export.movedTo")} className="mx-1 inline text-zinc-500 dark:text-zinc-400" />
                <span className="break-all font-mono text-indigo-700 dark:text-indigo-300">{g.example.to}</span>
              </div>
            )
          )}
        </>
      )}
    </li>
  );
}
