import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Folder, Plus, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import {
  libraryTagFields, type CreditRole, type LibraryArtistRole, type LibraryDirectory, type LibraryGroup,
  type LibraryQuery, type LibraryTagField,
} from "../api/types";
import { type MessageKey, useT } from "../i18n";
import { libraryParams } from "./libraryBrowse";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export const releasePath: LibraryTagField[] = ["genre", "albumartist", "year"];
const classicalPath: LibraryTagField[] = ["composer", "work", "performer"];

const tagLabels = {
  genre: "library.genre", albumartist: "library.albumArtist", year: "library.year", composer: "library.composer",
  work: "library.work", performer: "library.performer", conductor: "library.conductor", grouping: "library.grouping",
  label: "edition.factLabel",
} as const satisfies Record<LibraryTagField, MessageKey>;

export const creditLabels = {
  credit_main: "credit.main", credit_guest: "library.guest", credit_composer: "library.composer",
  credit_conductor: "library.conductor", credit_producer: "credit.producer", credit_performer: "library.performer",
  credit_remixer: "credit.remixer", credit: "credit.browse", main_artist: "builder.artist", guest_artist: "library.guest",
} as const satisfies Record<CreditRole | LibraryArtistRole, MessageKey>;

export type DrillValue<T extends LibraryTagField | LibraryArtistRole | CreditRole> = { field: T; key: string; value: string };
export type BrowseDirectory = Pick<LibraryDirectory, "folder_id" | "name" | "path">;

const limit = 36;
const muted = "text-xs text-zinc-500 dark:text-zinc-400";

function Counts({ albums, tracks }: { albums: number; tracks: number }) {
  const t = useT();
  return <span className={muted}>{t("count.album", { n: albums })} · {t("count.track", { n: tracks })}</span>;
}

function Choices({ field, query, choose, narrow }: {
  field: LibraryTagField | LibraryArtistRole;
  query: LibraryQuery;
  choose: (option: LibraryGroup) => void;
  narrow?: (option: LibraryGroup, role: CreditRole) => void;
}) {
  const t = useT();
  const [offset, setOffset] = useState(0);
  const [text, setText] = useState("");
  const values = useQuery({
    queryKey: ["library", "groups", field, query, offset, text],
    queryFn: ({ signal }) => {
      const params = libraryParams(query);
      params.set("offset", String(offset));
      params.set("limit", String(limit));
      if (text.trim()) params.set("value_search", text.trim());
      return field === "main_artist" || field === "guest_artist" || field === "credit"
        ? api.libraryArtists(field, params, signal)
        : api.libraryTagValues(field, params, signal);
    },
  });
  const total = values.data?.total ?? 0;
  return <div className="space-y-3">
    <input className="input w-full max-w-sm" type="search" value={text} maxLength={300}
      aria-label={t("library.searchValues")} placeholder={t("library.searchValues")} onChange={(e) => {
        setText(e.target.value);
        setOffset(0);
      }} />
    {values.error && <Alert tone="error">{values.error.message}</Alert>}
    {values.isPending && <p role="status">{t("common.loading")}</p>}
    {values.data && !total && <p className={muted} role="status">{t("library.noValues")}</p>}
    {total > 0 && <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {values.data?.items.map((choice) => <li key={choice.key} className="flex flex-col">
        <button type="button" className="card flex h-full w-full items-center justify-between gap-2 p-3 text-left hover:border-indigo-500"
          onClick={() => choose(choice)}>
          <div className="min-w-0">
            <div className="break-words text-sm font-medium">{choice.value}</div>
            <Counts albums={choice.albums} tracks={choice.tracks} />
          </div>
          <ChevronRight className="shrink-0 text-zinc-500" size={16} aria-hidden />
        </button>
        {choice.roles && <div className="flex flex-wrap gap-1 py-1">
          {(Object.keys(choice.roles) as CreditRole[]).map(key => <Button key={key} size="sm" variant="ghost"
            onClick={() => narrow?.(choice, key)}>
            {t(creditLabels[key])} · {choice.roles?.[key]}
          </Button>)}
        </div>}
      </li>)}
    </ul>}
    {total > limit && <div className="flex items-center justify-center gap-2">
      <Button size="sm" disabled={offset === 0} onClick={() => setOffset(offset - limit)}>{t("tools.previousPage")}</Button>
      <span className={muted}>{offset + 1}–{Math.min(offset + limit, total)} / {total}</span>
      <Button size="sm" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>{t("tools.nextPage")}</Button>
    </div>}
  </div>;
}

export function LibraryArtists({ role, query, changeRole, choose }: {
  role: LibraryArtistRole;
  query: LibraryQuery;
  changeRole: (role: LibraryArtistRole) => void;
  choose: (artist: DrillValue<LibraryArtistRole | CreditRole>) => void;
}) {
  const t = useT();
  return <section className="space-y-3" aria-label={t("library.artists")}>
    <div className="flex flex-wrap gap-2">
      <Button size="sm" variant={role === "main_artist" ? "primary" : "secondary"} aria-pressed={role === "main_artist"}
        onClick={() => changeRole("main_artist")}>{t("library.mainArtists")}</Button>
      <Button size="sm" variant={role === "guest_artist" ? "primary" : "secondary"} aria-pressed={role === "guest_artist"}
        onClick={() => changeRole("guest_artist")}>{t("library.guests")}</Button>
      <Button size="sm" variant={role === "credit" ? "primary" : "secondary"} aria-pressed={role === "credit"}
        onClick={() => changeRole("credit")}>{t("credit.browse")}</Button>
    </div>
    {role === "credit" && <p className={muted}>{t("credit.info")}</p>}
    <Choices key={JSON.stringify([role, query])} field={role} query={query}
      narrow={({ key, value }, field) => choose({ field, key, value })}
      choose={({ key, value }) => choose({ field: role, key, value })} />
  </section>;
}

export function LibraryTags({ path, trail, query, changePath, changeTrail, open }: {
  path: LibraryTagField[];
  trail: DrillValue<LibraryTagField>[];
  query: LibraryQuery;
  changePath: (path: LibraryTagField[]) => void;
  changeTrail: (trail: DrillValue<LibraryTagField>[]) => void;
  open: (mode: "albums" | "tracks") => void;
}) {
  const t = useT();
  const field = path[trail.length];
  const next = libraryTagFields.find((entry) => !path.includes(entry));
  return <section className="space-y-3" aria-label={t("library.tags")}>
    <details className="card px-4 py-3" data-testid="library-tag-path">
      <summary className="cursor-pointer text-sm font-medium">
        {t("library.tagPath")} · {path.map((entry) => t(tagLabels[entry])).join(" › ")}
      </summary>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={() => changePath(releasePath)}>{t("library.releasePath")}</Button>
        <Button size="sm" onClick={() => changePath(classicalPath)}>{t("library.classicalPath")}</Button>
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        {path.map((entry, index) => <div key={index} className="flex items-end gap-1">
          <label className="grid gap-1 text-xs">
            {t("library.pathStep", { n: index + 1 })}
            <select className="select" value={entry} onChange={(e) => changePath(path.map((value, i) =>
              i === index ? e.target.value as LibraryTagField : value))}>
              {libraryTagFields.filter((value) => value === entry || !path.includes(value)).map((value) =>
                <option key={value} value={value}>{t(tagLabels[value])}</option>)}
            </select>
          </label>
          {path.length > 1 && <Button size="sm" icon={X} iconOnly label={t("library.removeStep", { n: index + 1 })}
            onClick={() => changePath(path.filter((_, i) => i !== index))} />}
        </div>)}
        {next && path.length < 5 && <Button size="sm" icon={Plus} onClick={() => changePath([...path, next])}>{t("library.addStep")}</Button>}
      </div>
    </details>
    {trail.length > 0 && <div className="flex flex-wrap gap-2">
      <Button size="sm" onClick={() => open("albums")}>{t("library.showAlbums")}</Button>
      <Button size="sm" onClick={() => open("tracks")}>{t("library.showTracks")}</Button>
    </div>}
    {field && <>
      <h2 className="text-sm font-semibold">{t(tagLabels[field])}</h2>
      <Choices key={JSON.stringify([field, query])} field={field} query={query}
        choose={({ key, value }) => changeTrail([...trail, { field, key, value }])} />
    </>}
  </section>;
}

export function LibraryDirectories({ current, query, choose, open }: {
  current?: string;
  query: LibraryQuery;
  choose: (dir: BrowseDirectory) => void;
  open: (mode: "albums" | "tracks") => void;
}) {
  const t = useT();
  const folders = useQuery({
    queryKey: ["library", "directories", query],
    queryFn: ({ signal }) => api.libraryDirectories(libraryParams(query), signal),
  });
  return <section className="space-y-3" aria-label={t("library.folders")}>
    {current && <div className="flex flex-wrap items-center gap-2">
      <span className="mr-auto break-all text-sm font-medium">{current}</span>
      <Button size="sm" onClick={() => open("albums")}>{t("library.showAlbums")}</Button>
      <Button size="sm" onClick={() => open("tracks")}>{t("library.showTracks")}</Button>
    </div>}
    {folders.error && <Alert tone="error">{folders.error.message}</Alert>}
    {folders.isPending && <p role="status">{t("common.loading")}</p>}
    {folders.data?.items.length === 0 && <p className={muted} role="status">{t("library.noDirectories")}</p>}
    <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {folders.data?.items.map(({ folder_id, name, path, albums, tracks }) => <li key={path}>
        <button type="button" className="card flex h-full w-full items-center gap-3 p-3 text-left hover:border-indigo-500"
          title={path} onClick={() => choose({ folder_id, name, path })}>
          <Folder className="shrink-0 text-zinc-500" size={17} aria-hidden />
          <div className="min-w-0 flex-1">
            <div className="break-all text-sm font-medium">{name}</div>
            <Counts albums={albums} tracks={tracks} />
          </div>
          <ChevronRight className="shrink-0 text-zinc-500" size={16} aria-hidden />
        </button>
      </li>)}
    </ul>
  </section>;
}
