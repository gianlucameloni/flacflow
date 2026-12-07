import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { ApiError, api } from "../api/client";
import type { AlbumTracks, AllTracks, BulkAction, EditItem, HistoryResult, PictureAction, TrackRow, WorkspaceInfo } from "../api/types";
import { toast } from "../components/Toast";
import { tMsg, translate, type Msg } from "../i18n";
import { applyOpsLocal, modifiedKeys } from "../grid/tags";

export interface TrackActions {
  /** Per-track tag ops as ONE changeset (optimistic, reconciled with the server). */
  edit(items: EditItem[], label?: Msg): Promise<boolean>;
  bulk(action: BulkAction, ids: number[], params: Record<string, unknown>): Promise<HistoryResult | null>;
  pictures(body: {
    track_ids: number[];
    action: PictureAction;
    hash?: string;
    pic_type?: number;
    whole_album?: boolean;
  }): Promise<boolean>;
  restore(ids: number[]): Promise<boolean>;
  merge(albumIds: number[], target: number): Promise<HistoryResult | null>;
  move(ids: number[], target: number | null): Promise<HistoryResult | null>;
}

function patchTracks(qc: QueryClient, patch: (t: TrackRow) => TrackRow) {
  qc.setQueriesData<AlbumTracks>({ queryKey: ["album-tracks"] }, (d) =>
    d ? { ...d, tracks: d.tracks.map(patch) } : d,
  );
  qc.setQueriesData<AllTracks>({ queryKey: ["all-tracks"] }, (d) =>
    d ? { ...d, tracks: d.tracks.map(patch) } : d,
  );
}

function invalidateAll(qc: QueryClient) {
  for (const key of ["album-tracks", "all-tracks", "albums", "workspace"])
    void qc.invalidateQueries({ queryKey: [key] });
}

/**
 * Edits are sent one at a time, in the order they were made: two cell commits in quick
 * succession must not race on the server (the optimistic local patch is still immediate).
 */
let editQueue: Promise<unknown> = Promise.resolve();
function enqueueEdit<T>(job: () => Promise<T>): Promise<T> {
  const run = editQueue.then(job, job);
  editQueue = run.catch(() => undefined);
  return run;
}

/** Mutations of the tag grid. Every call is one changeset on the backend (one undo step). */
export function useTrackActions(): TrackActions {
  const qc = useQueryClient();
  return useMemo(() => {
    const fail = (e: unknown) => {
      toast(e instanceof ApiError || e instanceof Error ? e.message : String(e), "error");
    };
    const done = (res: HistoryResult, what?: string, kind: "info" | "warn" = "info") => {
      qc.setQueryData<WorkspaceInfo>(["workspace"], res.workspace);
      invalidateAll(qc);
      if (what) toast(what, kind);
    };
    return {
      async edit(items, label) {
        const byId = new Map(items.map((i) => [i.track_id, i.ops]));
        await Promise.all([
          qc.cancelQueries({ queryKey: ["album-tracks"] }),
          qc.cancelQueries({ queryKey: ["all-tracks"] }),
        ]);
        patchTracks(qc, (t) => {
          const ops = byId.get(t.id);
          if (!ops) return t;
          const tags = applyOpsLocal(t.tags, ops);
          const mk = modifiedKeys(t.original_tags, tags);
          return { ...t, tags, modified_keys: mk, modified: mk.length > 0 || t.pictures_modified };
        });
        return enqueueEdit(async () => {
          try {
            const res = await api.editTracks(items, label);
            done(res);
            return true;
          } catch (e) {
            fail(e);
            invalidateAll(qc); // roll back to the server state
            return false;
          }
        });
      },
      async bulk(action, ids, params) {
        try {
          const res = await api.bulk(action, ids, params);
          done(res, `${res.changeset ? tMsg(res.changeset.label) : translate("workspace.noChanges")}${res.changeset ? ` — ${translate("count.track", { n: res.changed_tracks ?? 0 })}` : ""}`, res.changeset ? "info" : "warn");
          return res;
        } catch (e) {
          fail(e);
          return null;
        }
      },
      async pictures(body) {
        try {
          done(await api.editPictures(body));
          return true;
        } catch (e) {
          fail(e);
          return false;
        }
      },
      async restore(ids) {
        try {
          done(await api.restoreTracks(ids), translate("workspace.revertedToOriginal"));
          return true;
        } catch (e) {
          fail(e);
          return false;
        }
      },
      async merge(albumIds, target) {
        try {
          const res = await api.mergeAlbums(albumIds, target);
          done(res, translate("workspace.albumsMerged"));
          return res;
        } catch (e) {
          fail(e);
          return null;
        }
      },
      async move(ids, target) {
        try {
          const res = await api.moveTracks(ids, target);
          done(res, res.changeset ? translate("workspace.tracksMoved") : translate("workspace.noTrackToMove"), res.changeset ? "info" : "warn");
          return res;
        } catch (e) {
          fail(e);
          return null;
        }
      },
    };
  }, [qc]);
}
