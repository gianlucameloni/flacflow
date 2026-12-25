import { useLocation } from "@tanstack/react-router";
import { useReport } from "../api/reviews";
import type { PlayerCopyRequest } from "../api/types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { playerCopyRunning, type PlayerCopyCategory, type PlayerCopyFolders, type PlayerCopyPreview, type PlayerCopySelection } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import { ConfirmDialog } from "./ConfirmDialog";
import { PlayerCopySelectionDialog } from "./PlayerCopySelectionDialog";
import { PlayerCopyProfiles } from "./PlayerCopyProfiles";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Progress } from "./ui/Progress";
import { Spinner } from "./ui/Spinner";

const FOLDERS = { source: "tools.playerCopySource", target: "tools.playerCopyTarget" } as const;
const CATEGORIES = {
  missing: "tools.playerCopyMissing",
  present: "tools.playerCopyPresent",
  conflict: "tools.playerCopyConflict",
  update: "tools.playerSyncChanged",
} as const;

export function PlayerCopyPanel() {
  const shared = useLocation().state.sharedReview;
  const t = useT();
  const id = shared?.kind === "player" ? shared.id : undefined;
  const report = useReport<PlayerCopyPreview, PlayerCopyRequest>(id);
  if (!id) return <Transfer />;
  if (report.error) return <Alert tone="error">{report.error.message}</Alert>;
  if (!report.data || report.data.status === "running") return <p role="status">{t("common.loading")}</p>;
  if (report.data.status !== "done") return <Alert tone="warn">{t("reviews.stopped")}</Alert>;
  return <Transfer key={id} initial={report.data.context} preview={report.data.rows[0]} />;
}

function Transfer({ initial, preview }: { initial?: PlayerCopyRequest; preview?: PlayerCopyPreview }) {
  const t = useT();
  const qc = useQueryClient();
  const [folders, setFolders] = useState<PlayerCopyFolders>({ source: initial?.source ?? "", target: initial?.target ?? "" });
  const [update, setUpdate] = useState(initial?.update ?? false);
  const [selection, setSelection] = useState<PlayerCopySelection | undefined>(initial?.selection);
  const [showSelection, setShowSelection] = useState(false);
  const [which, setWhich] = useState<keyof PlayerCopyFolders | null>(null);
  const [plan, setPlan] = useState<PlayerCopyPreview | null>(preview ?? null);
  const [confirmation, setConfirmation] = useState(false);
  const job = useQuery({
    queryKey: ["player-copy"],
    queryFn: api.playerCopyState,
    refetchInterval: (q) => playerCopyRunning(q.state.data) ? 1500 : false,
  });
  const check = useMutation({
    meta: { inline: true },
    mutationFn: api.playerCopyPreview,
    onSuccess: setPlan,
    onSettled: () => qc.invalidateQueries({queryKey: ["reviews"]}),
  });
  const start = useMutation({
    meta: { inline: true },
    mutationFn: api.playerCopyStart,
    onSuccess: (state) => qc.setQueryData(["player-copy"], state),
  });
  const cancel = useMutation({ mutationFn: api.playerCopyCancel });
  const running = playerCopyRunning(job.data);
  const pending = running || check.isPending || start.isPending;
  const required = plan?.required_bytes ?? plan?.bytes ?? 0;
  const enough = !!plan && required <= plan.free;
  const updates = plan?.counts.update ?? 0;
  const missing = plan?.counts.missing ?? 0;
  const copies = missing + updates;
  const categories: PlayerCopyCategory[] = update ? ["missing", "present", "conflict", "update"] : ["missing", "present", "conflict"];
  const action = updates > 0
    ? t("tools.playerSyncAction", { n: copies })
    : t("tools.playerCopyAction", { n: missing });
  const resetPreview = () => {
    setPlan(null);
    check.reset();
    start.reset();
  };
  const chooseFolders = (next: PlayerCopyFolders) => {
    setFolders(next);
    setUpdate(false);
    setSelection(undefined);
    resetPreview();
  };
  const pickSelection = (next?: PlayerCopySelection) => {
    setSelection(next);
    setShowSelection(false);
    resetPreview();
  };
  const request = { ...folders, selection, update };
  const ready = !pending && !!folders.source && !!folders.target;

  return (
    <div className="space-y-4">
      <div className="card space-y-4 p-4">
        {job.error && <Alert tone="error">{job.error.message}</Alert>}
        {job.data?.supported === false && <Alert tone="warn">{t("be.player_copy.unsupported")}</Alert>}
        <PlayerCopyProfiles folders={folders} disabled={pending || !job.data?.supported} onLoad={chooseFolders} />
        <div className="grid gap-3 md:grid-cols-2">
          {(["source", "target"] as const).map((role) => (
            <div key={role} className="space-y-1">
              <Button icon={FolderOpen} disabled={pending || !job.data?.supported} onClick={() => setWhich(role)}>
                {t(FOLDERS[role])}
              </Button>
              {folders[role] && <p className="break-all font-mono text-xs" data-testid={`player-copy-${role}`}>{folders[role]}</p>}
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Button disabled={!ready} onClick={() => setShowSelection(true)}>{t("tools.playerSelectionChoose")}</Button>
          {selection ? (
            <>
              <span>{t("tools.playerSelectionSummary", { albums: selection.albums.length, playlists: selection.playlists.length })}</span>
              <Button variant="ghost" disabled={pending} onClick={() => pickSelection()}>
                {t("tools.playerSelectionReset")}
              </Button>
            </>
          ) : <span>{t("tools.playerSelectionAll")}</span>}
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={update} disabled={!ready} onChange={(e) => {
            setUpdate(e.currentTarget.checked);
            resetPreview();
          }} />
          {t("tools.playerSyncOptIn")}
        </label>
        <Button
          disabled={!ready}
          onClick={() => {
            setPlan(null);
            start.reset();
            check.mutate(request);
          }}
        >
          {check.isPending && <Spinner />}
          {t("tools.playerCopyPreview")}
        </Button>
        {check.error && <Alert tone="error">{check.error.message}</Alert>}
      </div>
      {plan && !running && (
        <div className="card space-y-3 p-4" data-testid="player-copy-preview">
          <h2 className="font-semibold">{t("tools.playerCopyPreview")}</h2>
          <div className={update ? "grid gap-3 md:grid-cols-4" : "grid gap-3 md:grid-cols-3"}>
            {categories.map((category) => (
              <details key={category} className="min-w-0 rounded-chip border border-zinc-200 p-2 text-sm dark:border-zinc-700" data-testid={`player-copy-${category}`}>
                <summary className="cursor-pointer font-medium">{t(CATEGORIES[category], { n: plan.counts[category] })}</summary>
                <ul className="mt-1 max-h-48 space-y-1 overflow-auto break-all font-mono text-xs">
                  {plan.samples[category].map((path) => <li key={path}>{path}</li>)}
                </ul>
                {plan.counts[category] > plan.samples[category].length && (
                  <p className="pt-1 text-xs">{t("tools.playerCopyMore", { n: plan.counts[category] - plan.samples[category].length })}</p>
                )}
              </details>
            ))}
          </div>
          <p className="text-sm">{t("tools.playerCopySpace", { copy: fmtSize(plan.bytes), free: fmtSize(plan.free) })}</p>
          {plan.ignored_playlist_entries > 0 && (
            <Alert tone="warn">{t("tools.playerSelectionIgnored", { n: plan.ignored_playlist_entries })}</Alert>
          )}
          {required > plan.bytes ? (
            <Alert tone={enough ? "info" : "warn"}>{t("tools.playerCopyRequired", { size: fmtSize(required) })}</Alert>
          ) : !enough && <Alert tone="warn">{t("be.player_copy.space")}</Alert>}
          <Button variant="primary" disabled={pending || !enough || copies === 0} onClick={() => setConfirmation(true)}>
            {action}
          </Button>
        </div>
      )}
      {start.error && <Alert tone="error">{start.error.message}</Alert>}
      {!start.isPending && job.data && job.data.phase !== "idle" && (
        <div className="card space-y-3 p-4" data-testid="player-copy-result">
          <h2 className="font-semibold">
            {t(job.data.phase === "checking" ? "tools.playerCopyChecking"
              : job.data.phase === "copying" ? "tools.playerCopy"
              : job.data.phase === "cancelled" ? "tools.playerCopyCancelled"
              : job.data.phase === "error" ? "tools.playerCopyStopped"
              : "tools.playerCopyDone")}
          </h2>
          <p className="break-all font-mono text-xs">{job.data.target}</p>
          {running && <Progress done={job.data.done} total={job.data.total} />}
          <p className="text-sm">{t("tools.playerCopyResult", { n: job.data.done, size: fmtSize(job.data.bytes_copied) })}</p>
          {job.data.error && <Alert tone="error">{t.msg(job.data.error)}</Alert>}
          {running && <Button disabled={cancel.isPending} onClick={() => cancel.mutate()}>{t("common.cancel")}</Button>}
        </div>
      )}
      {showSelection && (
        <PlayerCopySelectionDialog folders={folders} selection={selection} onPick={pickSelection} onClose={() => setShowSelection(false)} />
      )}
      <ExportFolderPicker
        open={which !== null}
        title={t(FOLDERS[which ?? "source"])}
        kind="player"
        initial={which ? folders[which] : ""}
        onCancel={() => setWhich(null)}
        onPick={(path) => {
          if (!which) return;
          chooseFolders({ ...folders, [which]: path });
          setWhich(null);
        }}
      />
      <ConfirmDialog
        open={confirmation}
        title={t("tools.playerCopyConfirm")}
        message={<p className="break-words">{updates > 0
          ? t("tools.playerSyncConfirm", { target: folders.target, missing, updates })
          : t("tools.playerCopyConfirmBody", { target: folders.target })}</p>}
        confirmLabel={action}
        onCancel={() => setConfirmation(false)}
        onConfirm={() => {
          if (!plan || !enough || pending || copies === 0) return;
          cancel.reset();
          start.mutate({ ...request, token: plan.token });
          setPlan(null);
          setConfirmation(false);
        }}
      />
    </div>
  );
}
