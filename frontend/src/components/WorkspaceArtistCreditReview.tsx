import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { WorkspaceArtistCredit } from "../api/artistCredits";
import type { AlbumSummary } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

function CreditChoice({ credit, albums, expanded, busy, onSave }: {
  credit: WorkspaceArtistCredit;
  albums: Map<number, string>;
  expanded: boolean;
  busy: boolean;
  onSave: (separators: number[]) => void;
}) {
  const t = useT();
  const [picked, setPicked] = useState<number[]>([]);
  const names: string[] = [];
  let start = 0;
  for (const index of picked) {
    names.push(credit.parts.slice(start, index).join("").trim());
    start = index + 1;
  }
  names.push(credit.parts.slice(start).join("").trim());
  return (
    <details className="card p-3" open={expanded || undefined}>
      <summary className="cursor-pointer font-medium">{credit.original}</summary>
      <div className="mt-2 space-y-3">
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          {credit.fields.join(" · ")} · {t("count.track", { n: credit.tracks.length })}
        </p>
        <fieldset className="space-y-1" disabled={busy}>
          <legend className="text-sm font-medium">{t("artistCredits.pickSeparators")}</legend>
          {credit.parts.map((part, index) => index % 2 === 1 && (
            <label key={index} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={picked.includes(index)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, index].sort((a, b) => a - b) : picked.filter((i) => i !== index))}
              />
              <span>{t("artistCredits.separator", { separator: part.trim(), before: credit.parts[index - 1]!, after: credit.parts[index + 1]! })}</span>
            </label>
          ))}
        </fieldset>
        <ul className="flex flex-wrap gap-1" aria-label={t("artistCredits.names")} data-testid="credit-names">
          {names.filter(Boolean).map((name, index) => <li key={index}><Badge>{name}</Badge></li>)}
        </ul>
        {credit.existing_lists.length > 0 && (
          <div className="space-y-1 text-sm text-zinc-600 dark:text-zinc-400">
            <p>{t("artistCredits.existingLists")}</p>
            <ul>{credit.existing_lists.map(({ field, names }) => (
              <li key={JSON.stringify([field, names])}>{field} · {names.join(" · ")}</li>
            ))}</ul>
          </div>
        )}
        <details className="text-sm">
          <summary className="cursor-pointer">{t("artistCredits.affectedTracks")}</summary>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {credit.tracks.map((track) => (
              <li key={track.id}>{[albums.get(track.album_id), track.title].filter(Boolean).join(" · ")}</li>
            ))}
          </ul>
        </details>
        <div className="flex flex-wrap justify-end gap-2">
          <Button size="sm" disabled={busy} onClick={() => onSave([])}>{t("artistCredits.keep")}</Button>
          <Button size="sm" variant="primary" disabled={busy || picked.length === 0 || !names.every(Boolean)} onClick={() => onSave(picked)}>
            {t("artistCredits.confirmSplit")}
          </Button>
        </div>
      </div>
    </details>
  );
}

export function WorkspaceArtistCreditReview({ workspaceId, credits, albums, onClose }: {
  workspaceId: number;
  credits: WorkspaceArtistCredit[];
  albums: AlbumSummary[];
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["albums", "artist-credits", workspaceId] });
  const save = useMutation({
    mutationFn: api.confirmArtistCredit,
    onSuccess: async (result) => {
      toastUndoable(qc, result, t("artistCredits.saved", { n: result.tracks_changed }));
      await refresh();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "artist_credit.changed") void refresh();
    },
  });
  const names = new Map(albums.map((album) => [album.id, albumTitle(album)]));
  return (
    <Dialog open onClose={onClose} busy={save.isPending} title={t("artistCredits.review")}
      subtitle={t("artistCredits.help")} testId="workspace-artist-credit-review"
      footer={<Button disabled={save.isPending} onClick={onClose}>{t("common.close")}</Button>}
    >
      {save.error && <Alert tone="error">{save.error.message}</Alert>}
      {credits.length === 0 && <p role="status">{t("artistCredits.done")}</p>}
      {credits.map((credit) => (
        <CreditChoice key={credit.token} credit={credit} albums={names} expanded={credits.length === 1}
          busy={save.isPending} onSave={(separators) => save.mutate({
            workspace_id: workspaceId, token: credit.token, original: credit.original, separators,
          })}
        />
      ))}
    </Dialog>
  );
}
