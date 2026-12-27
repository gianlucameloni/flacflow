// Only the first automatic request after reopening can resume. Explicit retries,
// recalculations and edits in this document always get a new ID.
const opened = new Set<string>();

export function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
}

export function previewId(kind: "export" | "cleanup" | "archive", scope: string, albums?: number[] | null) {
  const name = "flacflow.preview." + kind;
  let id = newRequestId();
  try {
    const saved = localStorage.getItem(name);
    if (!opened.has(name) && saved) {
      const previous = JSON.parse(saved);
      if (previous?.scope === scope && /^\d+(-\d+){3}$/.test(previous.id)) id = previous.id;
    }
    localStorage.setItem(name, JSON.stringify({ scope, id, albums }));
  } catch {
    // Storage is optional in private browsing.
  }
  opened.add(name);
  return id;
}

// Mobile browsers can drop the connection while the screen is off. Reconnect
// with the same ID so a lost response doesn't start a second calculation.
export async function readPreview<T>(load: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  try {
    return await load();
  } catch (error) {
    if (!(error instanceof TypeError) || signal?.aborted) throw error;
    if (document.hidden || !navigator.onLine) {
      await new Promise<void>((resolve) => {
        function resume() {
          if (!signal?.aborted && (document.hidden || !navigator.onLine)) return;
          document.removeEventListener("visibilitychange", resume);
          window.removeEventListener("online", resume);
          signal?.removeEventListener("abort", resume);
          resolve();
        }
        document.addEventListener("visibilitychange", resume);
        window.addEventListener("online", resume);
        signal?.addEventListener("abort", resume);
      });
    }
    signal?.throwIfAborted();
    return load();
  }
}

export function savedSelection(scope: string): { id: string; albums: number[] } | null {
  if (opened.has("flacflow.preview.export")) return null;
  try {
    const saved = JSON.parse(localStorage.getItem("flacflow.preview.export") ?? "null");
    if (saved?.scope === scope && typeof saved.id === "string" &&
      Array.isArray(saved.albums) && saved.albums.every(Number.isSafeInteger)) return saved;
  } catch {
    // Use the selection from the URL.
  }
  return null;
}
