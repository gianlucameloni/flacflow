/** A tab that outlives a server update asks for page files that the new build no longer has. */

const RELOADED = "flacflow.reloadedFrom";

const entryScript = () =>
  document.querySelector<HTMLScriptElement>('script[type="module"][src]')?.src.split("/").pop() ?? "";

/** Whether the server now delivers a different build. A network error is not an update. */
export async function appUpdated(): Promise<boolean> {
  try {
    const response = await fetch(window.location.pathname, { cache: "no-store" });
    const entry = entryScript();
    return response.ok && !!entry && !(await response.text()).includes(entry);
  } catch {
    return false;
  }
}

/** Load a page. After an update, reload the tab at the requested address, once per build and never during playback. */
export async function loadPage<T>(load: () => Promise<T>): Promise<T> {
  try {
    return await load();
  } catch (error) {
    if (navigator.mediaSession?.playbackState === "playing" || !(await appUpdated())) throw error;
    const entry = entryScript();
    try {
      if (sessionStorage.getItem(RELOADED) === entry) throw error;
      sessionStorage.setItem(RELOADED, entry);
    } catch {
      throw error; // without storage nothing could stop a reload loop
    }
    window.location.reload();
    return new Promise<T>(() => {}); // keep the loading state until the browser leaves
  }
}
