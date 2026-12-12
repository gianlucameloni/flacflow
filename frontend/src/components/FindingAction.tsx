import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CloudDownload, Crosshair, ImageUp, Languages, Maximize2, Wrench } from "lucide-react";
import { useNavigate } from "@tanstack/react-router";
import { api } from "../api/client";
import type { AlbumSummary, ApplyAlternative, FindingAction as Action } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg, useT } from "../i18n";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

/** Opens a review panel of the album page (DESIGN 18.9): from the album page itself or from any list. */
export function useReview(albumId: number) {
  const navigate = useNavigate();
  return (kind: string, release?: string, field?: string) =>
    void navigate({
      to: "/album/$albumId",
      params: { albumId: String(albumId) },
      search: { review: kind, ...(release ? { release } : {}), ...(field ? { field } : {}) },
    });
}

/** An `apply` action: one POST to the action's endpoint, one undoable changeset. */
function ApplyButtons({ action, testId, onApplied }: { action: Extract<Action, { type: "apply" }>; testId: string; onApplied?: () => void }) {
  const t = useT();
  const label = (text: ApplyAlternative["label"]) => onApplied ? t("workspaceReview.applyAndNext", { action: tMsg(text) }) : tMsg(text);
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (v: { params: Record<string, unknown>; done?: ApplyAlternative["done"] }) => api.applyFinding(action.endpoint, v.params),
    onSuccess: (r, v) => {
      void qc.invalidateQueries();
      toastUndoable(qc, r, tMsg(v.done ?? action.done ?? action.label));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  return (
    <>
      <Button
        size="sm"
        icon={Wrench}
        disabled={m.isPending}
        onClick={() => m.mutate({ params: action.params, done: action.done }, { onSuccess: onApplied })}
        title={action.hint ? tMsg(action.hint) : undefined}
        data-testid={testId}
        data-action-type="apply"
      >
        {label(action.label)}
      </Button>
      {(action.alternatives ?? []).map((alt, i) => (
        <Button key={i} size="sm" variant="ghost" disabled={m.isPending} onClick={() => m.mutate({ params: alt.params, done: alt.done }, { onSuccess: onApplied })} data-testid="finding-alternative">
          {label(alt.label)}
        </Button>
      ))}
    </>
  );
}

/**
 * The one component behind every finding's action button (DESIGN 18.9): `apply` runs its endpoint, `review` opens
 * the review panel, `focus` goes to the field. Rendered the same in the album card, the status popover and the
 * details of the three densities.
 */
export function FindingAction({ album, action, focus, onApplied }: { album: AlbumSummary; action: Action; focus: (tag: string) => void; onApplied?: () => void }) {
  return (
    <>
      <OneAction album={album} action={action} focus={focus} onApplied={onApplied} testId="finding-action" />
      {(action.secondary ?? []).map((a, i) => (
        <OneAction key={i} album={album} action={a} focus={focus} onApplied={onApplied} testId="finding-action-secondary" />
      ))}
    </>
  );
}

const REVIEW_ICON = { cover: ImageUp, intl_titles: Languages, online_fill: CloudDownload } as const;

function OneAction({ album, action, focus, testId, onApplied }: { album: AlbumSummary; action: Action; focus: (tag: string) => void; testId: string; onApplied?: () => void }) {
  const review = useReview(album.id);
  if (action.type === "apply") return <ApplyButtons action={action} testId={testId} onApplied={onApplied} />;
  if (action.type === "review")
    return (
      <Button size="sm" icon={REVIEW_ICON[action.review_kind as keyof typeof REVIEW_ICON] ?? Maximize2} title={action.hint ? tMsg(action.hint) : undefined} data-testid={testId} data-action-type="review" data-review-kind={action.review_kind} onClick={() => review(action.review_kind, undefined, action.tag)}>
        {tMsg(action.label)}
      </Button>
    );
  return (
    <Button size="sm" icon={Crosshair} title={action.hint ? tMsg(action.hint) : undefined} data-testid={testId} data-action-type="focus" onClick={() => focus(action.tag)}>
      {tMsg(action.label)}
    </Button>
  );
}

/** «Keep as is» and «Restore» of a finding (DESIGN 18.9): a row of the workspace, nothing is written to the files. */
export function useKeepAsIs(album: AlbumSummary) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { key: string; restore?: boolean }) => (v.restore ? api.restoreFinding(album.id, v.key) : api.dismissFinding(album.id, v.key)),
    onSuccess: () => void qc.invalidateQueries(),
    onError: (e: Error) => toast(e.message, "error"),
  });
}
