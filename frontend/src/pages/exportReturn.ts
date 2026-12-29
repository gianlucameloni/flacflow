import type { Destination } from "../api/types";
import type { PreviewLayout } from "../components/ExportFiles";

export type ExportAlbumSearch = { only?: string; exclude?: string; selection?: string };

type ExportReturn = {
  workspaceId: number;
  exportKey: string;
  albumKey: string;
  albumId: number;
  search: ExportAlbumSearch;
  profileId: number;
  destinations: Record<Destination, boolean>;
  selected: number[];
  forced: number[];
  conflict: "skip" | "overwrite";
  layout: PreviewLayout;
  pageScroll: number;
  listScroll: number;
};

// Keep just the latest trip in this tab. The route keys distinguish a return
// from a new visit to the same URL.
let trip: ExportReturn | undefined;

export function rememberExportReturn(context: ExportReturn) {
  trip = context;
}

export function exportReturnForAlbum(workspaceId: number | undefined, albumId: number, key: string | undefined) {
  if (trip && trip.workspaceId === workspaceId && trip.albumId === albumId && trip.albumKey === key) return trip;
}

export function exportReturnForSetup(workspaceId: number | undefined, key: string | undefined, resumeKey: string | undefined) {
  if (trip && trip.workspaceId === workspaceId && (trip.exportKey === key || trip.albumKey === resumeKey)) return trip;
}

declare module "@tanstack/react-router" {
  interface HistoryState {
    exportResumeKey?: string;
  }
}
