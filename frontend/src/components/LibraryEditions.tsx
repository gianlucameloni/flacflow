import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { EditionOption } from "../api/types";
import { useListeners } from "../audio/listeners";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function LibraryEditions({ albumId, open }: { albumId: number; open: (id: number) => void }) {
  const t = useT();
  const client = useQueryClient();
  const { id } = useListeners();
  const options = useQuery({
    queryKey: ["library", "editions", albumId, id],
    queryFn: () => api.libraryEditions(albumId, id!),
    enabled: !!id,
  });
  const choice = useMutation({
    mutationFn: ({ other, action }: { other: number; action: string }) => api.chooseEdition(albumId, id!, other, action),
    onSuccess: () => client.invalidateQueries({ queryKey: ["library"] }),
  });
  if (options.error) return <Alert tone="warn">{options.error.message}</Alert>;
  const rows = options.data?.items ?? [];
  const current = rows.find(row => row.id === albumId);
  if (!current || rows.length < 2) return null;
  const members = rows.filter(row => row.state === "member");
  const editions = [...new Set(members.map(row => row.edition))];
  const copies = members.filter(row => row.edition === current.edition);
  function name(row: EditionOption, copy = false) {
    const title = row.label && row.title.includes(row.label) ? row.label : [row.title, row.label].filter(Boolean).join(" · ");
    const format = row.formats?.join(" / ");
    return [copy ? format : title, !copy && row.tracks && t("count.track", { n: row.tracks }),
      row.preferred && t("editions.favorite"), !row.available && t("library.offline")].filter(Boolean).join(" · ");
  }
  function select(label: string, values: EditionOption[], copy = false) {
    if (values.length < 2) return null;
    return <label className="flex min-w-0 flex-col gap-1">{label}
      <select className="select max-w-full" value={albumId} onChange={(e) => open(Number(e.target.value))}>
        {values.map((row, i) => <option key={row.id ?? -i} value={row.id ?? ""} disabled={!row.id}>
          {name(row, copy)}{values.some(other => other !== row && name(other, copy) === name(row, copy)) && row.folder && ` · ${row.folder}`}
        </option>)}
      </select>
    </label>;
  }
  function button(row: EditionOption, action: string, label: string) {
    return <Button size="sm" disabled={choice.isPending} onClick={() => choice.mutate({ other: row.id ?? albumId, action })}>{label}</Button>;
  }
  return <section className="card space-y-3 p-3 text-sm" data-testid="library-editions">
    {members.length > 1 && <div className="flex flex-wrap items-end gap-3">
      {select(t("library.edition"), editions.map(key => key === current.edition ? current :
        members.find(row => row.edition === key && row.available) ?? members.find(row => row.edition === key)!))}
      {select(t("editions.copy"), copies, true)}
      {current.preferred ? button(current, "clear", t("editions.clear")) : button(current, "prefer", t("editions.prefer"))}
    </div>}
    {members.some(row => row.preferred && !row.available) && <Alert tone="warn">
      {t("editions.offline")} {!current.preferred && button(current, "clear", t("editions.clear"))}
    </Alert>}
    <details>
      <summary className="cursor-pointer font-medium">{t("editions.manage")}</summary>
      <p className="my-2">{t("editions.help")}</p>
      {rows.filter(row => row.id && row.id !== albumId).map(row =>
        <div className="space-y-2 border-t border-current/20 py-2" key={row.id}>
          <button type="button" className="link text-left wrap-anywhere" onClick={() => open(row.id!)}>{name(row)} · {row.formats?.join(" / ")}</button>
          <div className="break-all text-xs">{row.folder}</div>
          <div className="flex flex-wrap gap-2">
            {row.state === "rejected" ? button(row, "restore", t("editions.restore")) : <>
              {(row.state !== "member" || row.edition === current.edition) && button(row, "edition", t("editions.add"))}
              {(row.state !== "member" || row.edition !== current.edition) && button(row, "quality", t("editions.same"))}
              {row.state === "member" ? button(row, "separate", t("editions.separate")) : button(row, "reject", t("editions.reject"))}
            </>}
          </div>
        </div>)}
    </details>
    {choice.error && <Alert tone="error">{choice.error.message}</Alert>}
  </section>;
}
