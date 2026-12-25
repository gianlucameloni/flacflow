import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { PlayerCopyFolders, PlayerCopySelection } from "../api/types";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Loading } from "./ui/QueryState";

const EMPTY: PlayerCopySelection = { albums: [], playlists: [] };

export function PlayerCopySelectionDialog({ folders, selection, onPick, onClose }: {
  folders: PlayerCopyFolders;
  selection?: PlayerCopySelection;
  onPick: (selection: PlayerCopySelection) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [draft, setDraft] = useState(selection ?? EMPTY);
  const [search, setSearch] = useState("");
  const q = useQuery({ queryKey: ["player-copy-catalog", folders], queryFn: () => api.playerCopyCatalog(folders), retry: false });
  const albums = q.data?.albums ?? [];
  const playlists = q.data?.playlists ?? [];
  const valid = {
    albums: draft.albums.filter((path) => albums.some((album) => album.path === path)),
    playlists: draft.playlists.filter((path) => playlists.includes(path)),
  };
  const contains = (label: string) => label.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase());
  const toggle = (group: keyof PlayerCopySelection, path: string, checked: boolean) => {
    setDraft({ ...draft, [group]: checked ? [...draft[group], path] : draft[group].filter((p) => p !== path) });
  };

  return (
    <Dialog
      enterPrimary
      open
      onClose={onClose}
      title={t("tools.playerSelectionChoose")}
      testId="player-copy-selection"
      footer={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" disabled={q.isFetching || !!q.error || valid.albums.length + valid.playlists.length === 0}
            onClick={() => onPick(valid)}>{t("common.apply")}</Button>
        </>
      }
    >
      {q.isPending && <Loading />}
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      {q.data && (
        <>
          <input className="input w-full" type="search" aria-label={t("tools.playerSelectionFilter")}
            placeholder={t("tools.playerSelectionFilter")} value={search} onChange={(e) => setSearch(e.currentTarget.value)} />
          <div className="grid gap-4 sm:grid-cols-2">
            <fieldset className="min-w-0 space-y-1">
              <legend className="text-sm font-medium">{t("tools.playerSelectionAlbums")}</legend>
              <ul className="max-h-60 space-y-1 overflow-auto break-words">
                {albums.filter(({ path }) => contains(path || t("tools.playerSelectionRoot"))).map(({ path, tracks }) => (
                  <li key={path}>
                    <label className="flex items-start gap-2 text-sm">
                      <input type="checkbox" checked={draft.albums.includes(path)} onChange={(e) => toggle("albums", path, e.currentTarget.checked)} />
                      <span>{path || t("tools.playerSelectionRoot")} <span className="text-zinc-500 dark:text-zinc-400">{t("count.track", { n: tracks })}</span></span>
                    </label>
                  </li>
                ))}
              </ul>
            </fieldset>
            <fieldset className="min-w-0 space-y-1">
              <legend className="text-sm font-medium">{t("tools.playerSelectionPlaylists")}</legend>
              <ul className="max-h-60 space-y-1 overflow-auto break-words">
                {playlists.filter(contains).map((path) => (
                  <li key={path}>
                    <label className="flex items-start gap-2 text-sm">
                      <input type="checkbox" checked={draft.playlists.includes(path)} onChange={(e) => toggle("playlists", path, e.currentTarget.checked)} />
                      <span>{path}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </fieldset>
          </div>
        </>
      )}
    </Dialog>
  );
}
