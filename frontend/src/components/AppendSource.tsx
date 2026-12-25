import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type SavedWorkspace } from "../api/client";
import type { BrowseEntry } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Loading } from "./ui/QueryState";

export function AppendSource({ id, roots, relink }: { id: number; roots: string[]; relink?: { item: SavedWorkspace; archive: string } }) {
  const t = useT();
  const qc = useQueryClient();
  const [open, show] = useState(false);
  const [path, navigate] = useState("");
  const [choice, select] = useState<BrowseEntry>();
  const browse = useQuery({ queryKey: ["append", path], queryFn: () => api.browse(path), enabled: open });
  const preview = useQuery({ queryKey: ["append-preview", id, choice?.path], queryFn: () => api.previewSource(id, choice!.path),
    enabled: open && !!choice && !relink, retry: false });
  const title = relink ? t("append.relink", { name: relink.archive }) : t("append.title");
  const add = useMutation({
    mutationFn: (source: string) => relink ? api.relink(relink.item, relink.archive, source) : api.appendSource(id, source),
    onSuccess: () => { show(false); select(undefined); void qc.invalidateQueries(); },
  });
  const move = (p: string) => { navigate(p); select(undefined); add.reset(); };
  return <>
    <Button onClick={() => show(true)}>{title}</Button>
    <Dialog enterPrimary open={open} title={title} subtitle={path || "/"} busy={add.isPending} onClose={() => show(false)}
      footer={<Button variant="primary" disabled={!choice || add.isPending || (!relink && (!preview.data || preview.isFetching || !!preview.error))} onClick={() => choice && add.mutate(choice.path)}>
        {add.isPending ? t("common.loading") : relink ? t("append.verify") : t("append.action")}
      </Button>}>
      <p className="text-sm">{relink ? t("append.same") : t("be.workspace.add_formats")}</p>
      {(browse.error || add.error) && <Alert tone="error">{(browse.error ?? add.error)?.message}</Alert>}
      {!relink && choice && preview.error && <Alert tone="error">{preview.error.message}</Alert>}
      {browse.isPending && <Loading />}
      <fieldset disabled={add.isPending} className="my-3 max-h-72 overflow-auto divide-y">
        {browse.data?.parent != null && <Button onClick={() => move(browse.data!.parent!)}>..</Button>}
        {browse.data?.entries.filter(e => !relink || e.kind !== "cue").map(e => {
          const overlap = relink ? e.kind !== "zip" : roots.some(r => !r || r === e.path || e.path.startsWith(r + "/") || r.startsWith(e.path + "/"));
          return <div key={e.path} className="flex items-center justify-between gap-2 py-2 text-sm">
            <label className="break-all"><input type="radio" name="append" disabled={overlap || !!e.error}
              checked={choice?.path === e.path} onChange={() => { select(e); add.reset(); }} /> {e.name}</label>
            {overlap && !relink && <span className="text-xs">{t("append.overlap")}</span>}
            {e.kind === "folder" && <Button size="sm" onClick={() => move(e.path)}>{t("append.browse")}</Button>}
          </div>;
        })}
      </fieldset>
      {choice && <p className="break-all">{choice.path} · {t("count.track", { n: preview.data?.tracks ?? choice.flac_count })}{choice.capped && "+"}</p>}
      {!relink && choice && preview.isFetching && <Loading />}
      {!relink && choice && preview.data && <div className="my-2 space-y-1 break-all text-sm">
        <p>{t("count.album", { n: preview.data.count })}{preview.data.capped && "+"}{preview.data.size != null && <> · {t("append.temporary", { size: fmtSize(preview.data.size) })}</>}</p>
        <p>{preview.data.names.join(" · ")}{preview.data.count > preview.data.names.length && "…"}</p>
        {!!preview.data.matches.length && <Alert tone="warn">{t("append.match", { names: preview.data.matches.join(", ") })}</Alert>}
      </div>}
      {!relink && (choice?.kind === "zip" || choice?.kind === "cue" || roots.some(r => /\.(zip|cue)$/i.test(r))) && <Alert tone="info">{t("be.workspace.mixed_keep")}</Alert>}
    </Dialog>
  </>;
}
