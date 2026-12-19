import { Music } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";

export function Cover({ albumId, has, size = 64, px = 48 }: { albumId: number; has: boolean; size?: number; px?: number }) {
  const t = useT();
  const [failed, setFailed] = useState(false);
  const style = { width: px, height: px };
  if (!has || failed) {
    return (
      <div
        style={style}
        className="flex shrink-0 items-center justify-center rounded-(--radius-cover) bg-zinc-200 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-500"
        role="img"
        aria-label={t("workspace.noCover")}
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
      className="shrink-0 rounded-(--radius-cover) object-cover"
      onError={() => setFailed(true)}
    />
  );
}
