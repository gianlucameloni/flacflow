import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Crosshair, ImageUp, Languages, PanelRightOpen, Wrench } from "lucide-react";
import { useNavigate } from "@tanstack/react-router";
import { api } from "../api/client";
import type { AlbumSummary, ApplyAlternative, FindingAction as Action } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { tMsg } from "../i18n";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

/** Opens a review panel of the album page (DESIGN 18.9): from the album page itself or from any list. */
export function useReview(albumId: number) {
  const navigate = useNavigate();
  return (kind: string, release?: string) =>
    void navigate({ to: "/album/$albumId", params: { albumId: String(albumId) }, search: { review: kind, ...(release ? { release } : {}) } });
}

/** An `apply` action: one POST to the action's endpoint, one undoable changeset. */
function ApplyButtons({ action, testId }: { action: Extract<Action, { type: "apply" }>; testId: string }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (v: { params: Record<string, unknown>; done?: ApplyAlternative["done"] }) => api.applyFinding(action.endpoint, v.params),
    onSuccess: (_d, v) => {
      void qc.invalidateQueries();
      toastUndoable(qc, tMsg(v.done ?? action.done ?? action.label));
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
  return (
    <>
      <Button
        size="sm"
        icon={Wrench}
        disabled={m.isPending}
        onClick={() => m.mutate({ params: action.params, done: action.done })}
        title={action.hint ? tMsg(action.hint) : undefined}
        data-testid={testId}
        data-action-type="apply"
      >
        {tMsg(action.label)}
      </Button>
      {(action.alternatives ?? []).map((alt, i) => (
        <Button key={i} size="sm" variant="ghost" disabled={m.isPending} onClick={() => m.mutate({ params: alt.params, done: alt.done })} data-testid="finding-alternative">
          {tMsg(alt.label)}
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
export function FindingAction({ album, action, focus }: { album: AlbumSummary; action: Action; focus: (tag: string) => void }) {
  const review = useReview(album.id);
  const testId = "finding-action";
  if (action.type === "apply") return <ApplyButtons action={action} testId={testId} />;
  if (action.type === "review")
    return (
      <Button size="sm" icon={action.review_kind === "cover" ? ImageUp : action.review_kind === "intl_titles" ? Languages : PanelRightOpen} title={action.hint ? tMsg(action.hint) : undefined} data-testid={testId} data-action-type="review" onClick={() => review(action.review_kind)}>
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
