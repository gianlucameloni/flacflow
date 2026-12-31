import { useState } from "react";
import { Dialog } from "./ui/Dialog";
import { TrackComparison } from "./TrackComparison";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { EditionOption } from "../api/types";
import { useListeners } from "../audio/listeners";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function useAlbumEditions(albumId: number, variants: { id: number }[] = []) {
  const { id } = useListeners();
  const options = useQuery({
    queryKey: ["library", "editions", albumId, id],
    queryFn: () => api.libraryEditions(albumId, id!),
    enabled: !!id,
  });
  const rows = options.data?.items ?? [];
  const others = rows.filter(row => row.id !== albumId);
  const candidates = others.filter(row => !row.format_ids ||
    (!row.format_ids.includes(albumId) && row.format_ids[0] === row.id));
  // Format grouping is a playback convenience. Keep manual comparisons available in Files.
  const secondary = !options.error && others.every(row => row.state === "rejected" ||
    (row.state === "suggestion" && variants.some(v => v.id === row.id)));
  const suggestions = candidates.filter(row => row.state === "suggestion" && !variants.some(v => v.id === row.id));
  return { albumId, rows, candidates, secondary, suggestions, id, error: options.error };
}

export function LibraryEditions({ data, open }: {
  data: ReturnType<typeof useAlbumEditions>; open: (id: number) => void;
}) {
  const { albumId, rows, candidates, secondary, suggestions, id, error } = data;
  const t = useT();
  const client = useQueryClient();
  const [manage, setManage] = useState(false);
  const [other, compare] = useState<EditionOption>();
  const comparison = useQuery({
    queryKey: ["library", "comparison", albumId, other?.id],
    queryFn: () => api.compareEditions(albumId, other!.id!),
    enabled: !!other?.id, retry: false,
  });
  const current = rows.find(row => row.id === albumId);
  const [individual, setIndividual] = useState(false);
  const canGroup = candidates.length > 0 && rows.some(row => row.format_ids);
  const grouped = canGroup && !individual;
  const choice = useMutation({
    mutationFn: ({ row, action }: { row: EditionOption; action: string }) => {
      const batch = grouped && (current?.format_ids || row.format_ids) && !["prefer", "clear"].includes(action);
      return api.chooseEdition(albumId, id!, row.id ?? albumId, action,
        batch ? current?.format_ids ?? [albumId] : undefined, batch ? row.format_ids ?? [row.id!] : undefined);
    },
    onSuccess: () => {
      setManage(false);
      setIndividual(false);
      return client.invalidateQueries({ queryKey: ["library"] });
    },
  });
  if (error) return <Alert tone="warn">{error.message}</Alert>;
  if (!current || rows.length < 2) return null;
  const members = rows.filter(row => row.state === "member");
  const editions = [...new Set(members.map(row => row.edition))];
  const editionCopies = members.filter(row => row.edition === current.edition);
  const masters = [...new Set(editionCopies.map(row => row.mastering || ""))];
  const copies = editionCopies.filter(row => (row.mastering || "") === (current.mastering || ""));
  function name(row: EditionOption, copy = false, omitTitle = false) {
    const title = row.label && (omitTitle || row.title.includes(row.label)) ? row.label : [row.title, row.label].filter(Boolean).join(" · ");
    const format = row.formats?.join(" / ");
    return [copy ? format : title, !copy && row.tracks && t("count.track", { n: row.tracks }),
      row.preferred && t("editions.favorite"), !row.available && t("library.offline")].filter(Boolean).join(" · ");
  }
  function formats(row: EditionOption) {
    return grouped && row.format_ids ? rows.filter(r => r.id && row.format_ids!.includes(r.id)) : [row];
  }
  function description(row: EditionOption) {
    return [name(row), row.mastering, formats(row).flatMap(r => r.formats ?? []).join(" / ")].filter(Boolean).join(" · ");
  }
  function select(label: string, values: EditionOption[], copy = false) {
    if (values.length < 2) return null;
    const sharedTitle = values.every(row => row.title === values[0]?.title);
    const names = values.map(row => name(row, copy, sharedTitle));
    return <label className="flex min-w-0 max-w-full flex-col gap-1"><span className="record-muted">{label}</span>
      <select className="select max-w-full" value={albumId} onChange={(e) => open(Number(e.target.value))}>
        {values.map((row, i) => <option key={row.id ?? -i} value={row.id ?? ""} disabled={!row.id}>
          {names[i]}{names.some((text, j) => i !== j && text === names[i]) && row.folder && ` · ${row.folder}`}
        </option>)}
      </select>
    </label>;
  }
  function button(row: EditionOption, action: string, label: string, size: "md" | "sm" = "sm") {
    return <Button size={size} disabled={choice.isPending} onClick={() => choice.mutate({ row, action })}>{label}</Button>;
  }
  const title = !secondary ? t("editions.manage") : rows.some(row => row.state === "rejected")
    ? t("editions.reviewCopies") : t("editions.compareCopies");
  const prompt = members.length === 1 && suggestions.length > 0;
  return <section className={`flex min-w-0 flex-wrap gap-2 text-sm ${members.length > 1 ? "items-end" : "items-center"}`} data-testid="library-editions">
    {other && <Dialog open title={t("align.compare")} size="xl" onClose={() => compare(undefined)}
      footer={<Button onClick={() => compare(undefined)}>{t("common.close")}</Button>}>
      {comparison.isPending && t("common.loading")}
      {comparison.error && <Alert tone="error">{comparison.error.message}</Alert>}
      {comparison.data && <TrackComparison key={albumId + "-" + other.id} data={comparison.data}
        labels={[current.label || current.title, other.label || other.title]} folders={[current.folder, other.folder]} />}
    </Dialog>}
    {members.length > 1 && <>
      {select(t("library.edition"), editions.map(key => key === current.edition ? current :
        members.find(row => row.edition === key && row.available && row.formats?.[0]?.split(" ")[0] === current.formats?.[0]?.split(" ")[0]) ??
        members.find(row => row.edition === key && row.available) ?? members.find(row => row.edition === key)!))}
      {masters.length > 1 && <label className="flex min-w-0 max-w-full flex-col gap-1"><span className="record-muted">{t("exportSettings.mastering")}</span>
        <select className="select max-w-full" value={current.mastering || ""} onChange={(e) => {
          const candidates = editionCopies.filter(row => (row.mastering || "") === e.target.value);
          const target = candidates.find(row => row.available) ?? candidates.find(row => row.id);
          if (target?.id) open(target.id);
        }}>
          {masters.map(master => <option key={master} value={master}
            disabled={!editionCopies.some(row => row.id && (row.mastering || "") === master)}>
            {master || t("editions.unknownMaster")}
          </option>)}
        </select>
      </label>}
      {copies.some(row => row.id && !current.format_ids?.includes(row.id)) && select(t("editions.copy"), copies, true)}
      {current.preferred ? button(current, "clear", t("editions.clear"), "md") : button(current, "prefer", t("editions.prefer"), "md")}
    </>}
    {members.some(row => row.preferred && !row.available) && <Alert tone="warn">
      {t("editions.offline")} {!current.preferred && button(current, "clear", t("editions.clear"))}
    </Alert>}
    {prompt && <span className="record-muted">{t("editions.possible", { n: suggestions.length })}</span>}
    <Button size={secondary ? "sm" : "md"} onClick={() => { choice.reset(); setManage(true); }}>
      {prompt ? t("editions.review") : title}
    </Button>
    {manage && <Dialog open title={title} size="lg" busy={choice.isPending} onClose={() => setManage(false)}
      footer={<Button disabled={choice.isPending} onClick={() => setManage(false)}>{t("common.close")}</Button>}>
      <p className="my-2">{t("editions.help")}</p>
      {canGroup && <label className="flex items-center gap-2">
        <input type="checkbox" checked={!individual} disabled={choice.isPending}
          onChange={event => setIndividual(!event.target.checked)} />
        {t("editions.linkFormats")}
      </label>}
      <div className="my-3 wrap-anywhere">
        <strong>{t("editions.current")}</strong>
        <p>{description(current)}</p>
        {formats(current).map(r => <div key={r.id} className="break-all text-xs">{r.folder}</div>)}
      </div>
      {(grouped ? candidates : rows).filter(row => row.id && row.id !== albumId).map(row =>
        <div className="space-y-2 border-t border-current/20 py-2" key={row.id}>
          <button type="button" className="link text-left wrap-anywhere" onClick={() => open(row.id!)}>{description(row)}</button>
          {formats(row).map(r => <div key={r.id} className="break-all text-xs">{r.folder}</div>)}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={!row.available || !current.available} onClick={() => compare(row)}>{t("align.compare")}</Button>
            {row.state === "rejected" ? button(row, "restore", t("editions.restore")) : <>
              {(row.state !== "member" || row.edition === current.edition) && button(row, "edition", t("editions.add"))}
              {(row.state !== "member" || row.edition !== current.edition) && (grouped && row.tracks !== current.tracks
                ? <details><summary className="cursor-pointer">{t("editions.more")}</summary>
                  {button(row, "quality", t("editions.same"))}</details>
                : button(row, "quality", t("editions.same")))}
              {row.state === "member" ? button(row, "separate", t("editions.separate")) : button(row, "reject", t("editions.reject"))}
            </>}
          </div>
        </div>)}
      {choice.error && <Alert tone="error">{choice.error.message}</Alert>}
    </Dialog>}
    {!manage && choice.error && <Alert tone="error">{choice.error.message}</Alert>}
  </section>;
}
