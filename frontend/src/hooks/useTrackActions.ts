import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { ApiError, api } from "../api/client";
import { refreshAfterHistory } from "../api/historyQueue";
import type { AlbumTracks, AllTracks, BulkAction, EditItem, HistoryResult, PictureAction, TrackRow, WorkspaceInfo } from "../api/types";
import { toast } from "../components/Toast";
import { tMsg, translate, type Msg } from "../i18n";
import { applyOpsLocal, lookup, modifiedKeys } from "../grid/tags";

export interface TrackActions {
  /** Per-track tag ops as ONE changeset (optimistic, reconciled with the server). */
  edit(items: EditItem[], label?: Msg): Promise<HistoryResult | null>;
  bulk(action: BulkAction, ids: number[], params: Record<string, unknown>): Promise<HistoryResult | null>;
  pictures(body: {
    track_ids: number[];
    action: PictureAction;
    hash?: string;
    pic_type?: number;
    whole_album?: boolean;
  }): Promise<HistoryResult | null>;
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

/** Mutations of the tag grid. Every call is one changeset on the backend (one undo step). */
export function useTrackActions(): TrackActions {
  const qc = useQueryClient();
  return useMemo(() => {
    const fail = (e: unknown) => {
      toast(e instanceof ApiError || e instanceof Error ? e.message : String(e), "error");
    };
    const done = (res: HistoryResult, what?: string, kind: "info" | "warn" = "info") => {
      qc.setQueryData<WorkspaceInfo>(["workspace"], res.workspace);
      refreshAfterHistory(qc);
      if (what) toast(what, kind);
    };
    return {
      async edit(items, label) {
        // Preserve the editor's opening values even if another tab refreshed the cache.
        const guarded = items.map((item) => ({ ...item }));
        const byId = new Map(guarded.map((item) => [item.track_id, item]));
        void qc.cancelQueries({ queryKey: ["album-tracks"] });
        void qc.cancelQueries({ queryKey: ["all-tracks"] });
        patchTracks(qc, (t) => {
          const item = byId.get(t.id);
          if (!item) return t;
          if (!item.expected_tags) {
            const keys = item.ops.flatMap((op) => op.new_key ? [op.key, op.new_key] : [op.key]);
            item.expected_tags = Object.fromEntries(keys.map((key) => [key, lookup(t.tags, key) ?? []]));
          }
          const tags = applyOpsLocal(t.tags, item.ops);
          const mk = modifiedKeys(t.original_tags, tags);
          return { ...t, tags, modified_keys: mk, modified: mk.length > 0 || t.pictures_modified };
        });
        try {
          const res = await api.editTracks(guarded, label, qc.getQueryData<WorkspaceInfo>(["workspace"])?.id);
          done(res);
          return res;
        } catch (e) {
          fail(e);
          refreshAfterHistory(qc); // roll back to the server state
          return null;
        }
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
          const res = await api.editPictures(body);
          done(res);
          return res;
        } catch (e) {
          fail(e);
          return null;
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
