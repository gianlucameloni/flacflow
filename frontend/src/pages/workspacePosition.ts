import { useRouter } from "@tanstack/react-router";
import { useEffect, useLayoutEffect } from "react";

// Keep the return point only for a trip from the album table into an album.
let position: { workspaceId: number; albumId: number; missing?: string; top: number; scroll: number } | undefined;

export function workspaceFilter(albumId: number) {
  return position?.albumId === albumId ? position.missing : undefined;
}

function row(id: number) {
  return document.querySelector<HTMLElement>(`tr[data-album-id="${id}"]`);
}

export function useWorkspacePosition(workspaceId: number | undefined, missing: string | undefined, ready: boolean) {
  const router = useRouter();
  useEffect(() => router.subscribe("onBeforeNavigate", ({ fromLocation, toLocation }) => {
    if (workspaceId === undefined || fromLocation?.pathname !== "/") return;
    const albumId = Number(toLocation.pathname.match(/^\/album\/(\d+)$/)?.[1]);
    const target = row(albumId);
    if (!target) return;
    position = { workspaceId, albumId, missing, top: target.getBoundingClientRect().top, scroll: window.scrollY };
  }), [router, workspaceId, missing]);

  useLayoutEffect(() => {
    const saved = position;
    if (!ready || !saved) return;
    if (saved.workspaceId !== workspaceId || saved.missing !== missing) {
      position = undefined;
      return;
    }
    const frame = requestAnimationFrame(() => {
      position = undefined;
      const target = row(saved.albumId);
      const top = target && saved.top >= 0 && saved.top < window.innerHeight
        ? window.scrollY + target.getBoundingClientRect().top - saved.top : saved.scroll;
      window.scrollTo({ top, behavior: "instant" });
    });
    return () => cancelAnimationFrame(frame);
  }, [workspaceId, missing, ready]);
}
