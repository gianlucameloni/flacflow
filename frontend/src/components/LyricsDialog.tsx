import { useEffect, useState } from "react";
import { useLyricsFetch } from "../hooks/useLyrics";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type Scope = "all" | "albums" | "tracks";

/**
 * "Fetch lyrics…" (DESIGN 18.1): scope, replace-existing and a note about the network. The scopes on offer
 * follow the context the dialog was opened from; the narrowest one is preselected.
 */
export function LyricsDialog({
  open,
  onClose,
  albumIds,
  albumLabel,
  trackIds,
}: {
  open: boolean;
  onClose: () => void;
  /** albums the dialog may be limited to (the album being viewed, or the selected ones) */
  albumIds?: number[];
  albumLabel?: string;
  /** the selected tracks */
  trackIds?: number[];
}) {
  const t = useT();
  const fetchLyrics = useLyricsFetch();
  const hasTracks = (trackIds?.length ?? 0) > 0;
  const hasAlbums = (albumIds?.length ?? 0) > 0;
  const initial: Scope = hasTracks ? "tracks" : hasAlbums ? "albums" : "all";
  const [scope, setScope] = useState<Scope>(initial);
  const [overwrite, setOverwrite] = useState(false);
  useEffect(() => {
    if (open) setScope(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const start = () =>
    fetchLyrics.mutate(
      { scope, album_ids: scope === "albums" ? albumIds : undefined, track_ids: scope === "tracks" ? trackIds : undefined, overwrite },
      { onSuccess: onClose },
    );
  const options: { value: Scope; label: string }[] = [
    { value: "all", label: t("lyrics.scopeAll") },
    ...(hasAlbums ? [{ value: "albums" as const, label: albumLabel ?? t("lyrics.scopeAlbums", { n: albumIds!.length }) }] : []),
    ...(hasTracks ? [{ value: "tracks" as const, label: t("lyrics.scopeTracks", { n: trackIds!.length }) }] : []),
  ];
  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      title={t("lyrics.title")}
      size="sm"
      testId="lyrics-dialog"
      busy={fetchLyrics.isPending}
      footer={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" data-testid="lyrics-start" disabled={fetchLyrics.isPending} onClick={start}>
            {t("lyrics.start")}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm">
        <fieldset className="space-y-1">
          <legend className="mb-1 text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("lyrics.scope")}</legend>
          {options.map((o) => (
            <label key={o.value} className="flex items-center gap-2">
              <input type="radio" name="lyrics-scope" value={o.value} checked={scope === o.value} onChange={() => setScope(o.value)} data-testid={`lyrics-scope-${o.value}`} />
              {o.label}
            </label>
          ))}
        </fieldset>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} data-testid="lyrics-overwrite" />
          {t("lyrics.overwrite")}
        </label>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("lyrics.note")}</p>
      </div>
    </Dialog>
  );
}
