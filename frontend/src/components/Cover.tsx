import { Music } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";

export function Cover({ albumId, has, size = 64, px = 48 }: { albumId: number; has: boolean; size?: number; px?: number }) {
  const [failed, setFailed] = useState(false);
  const style = { width: px, height: px };
  if (!has || failed) {
    return (
      <div
        style={style}
        className="flex shrink-0 items-center justify-center rounded bg-zinc-200 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-500"
        role="img"
        aria-label="Nessuna copertina"
      >
        <Music size={Math.round(px / 3)} aria-hidden />
      </div>
    );
  }
  return (
    <img
      src={api.coverUrl(albumId, size)}
      alt=""
      loading="lazy"
      style={style}
      className="shrink-0 rounded object-cover"
      onError={() => setFailed(true)}
    />
  );
}
