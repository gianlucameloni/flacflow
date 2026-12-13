// The current workspace's choices also survive navigation and a reload in this tab.
const KEY = "flacflow.exportAlbumFolderSuffixes";

export function readExportSuffixes(workspaceId: number | undefined): Record<number, string> {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) ?? "null");
    if (saved && saved.workspaceId === workspaceId) return saved.suffixes;
  } catch {
    // A blocked or invalid store starts with the profile names.
  }
  return {};
}

export function saveExportSuffixes(workspaceId: number | undefined, suffixes: Record<number, string>) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ workspaceId, suffixes }));
  } catch {
    // The form still holds the choices for the current export.
  }
}
