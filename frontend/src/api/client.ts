import type {
  AlbumSummary,
  AlbumTracks,
  BrowseResult,
  WorkspaceInfo,
} from "./types";

// Relative URLs on purpose: the app may be served behind a reverse proxy / under a path.
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") msg = body.detail;
      else if (body.detail) msg = JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  browse: (path: string) =>
    request<BrowseResult>(`api/browse?path=${encodeURIComponent(path)}`),
  workspace: () => request<WorkspaceInfo>("api/workspace"),
  openWorkspace: (path: string) =>
    request<WorkspaceInfo>("api/workspace/open", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  closeWorkspace: () => request<void>("api/workspace", { method: "DELETE" }),
  albums: () => request<AlbumSummary[]>("api/albums"),
  albumTracks: (id: number) => request<AlbumTracks>(`api/albums/${id}/tracks`),
  undo: () => request<unknown>("api/workspace/undo", { method: "POST" }),
  redo: () => request<unknown>("api/workspace/redo", { method: "POST" }),
  restoreAlbum: (albumId: number) =>
    request<unknown>("api/workspace/restore", {
      method: "POST",
      body: JSON.stringify({ album_id: albumId }),
    }),
  coverUrl: (albumId: number, size = 128) =>
    `api/albums/${albumId}/cover?size=${size}`,
};
