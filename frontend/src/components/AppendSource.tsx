import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { BrowseEntry } from "../api/types";
import { useT } from "../i18n";
import { fmtSize } from "../lib";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function AppendSource({ id, roots }: { id: number; roots: string[] }) {
  const t = useT();
  const qc = useQueryClient();
  const [open, show] = useState(false);
  const [path, navigate] = useState("");
  const [choice, select] = useState<BrowseEntry>();
  const browse = useQuery({ queryKey: ["append", path], queryFn: () => api.browse(path), enabled: open });
  const add = useMutation({
    mutationFn: (source: string) => api.appendSource(id, source),
    onSuccess: () => { show(false); select(undefined); void qc.invalidateQueries(); },
  });
  const move = (p: string) => { navigate(p); select(undefined); add.reset(); };
  return <>
    <Button onClick={() => show(true)}>{t("append.title")}</Button>
    <Dialog open={open} title={t("append.title")} subtitle={path || "/"} busy={add.isPending} onClose={() => show(false)}
      footer={<Button variant="primary" disabled={!choice || add.isPending} onClick={() => choice && add.mutate(choice.path)}>
        {add.isPending ? t("common.loading") : t("append.action")}
      </Button>}>
      <p className="text-sm">{t("be.workspace.add_formats")}</p>
      {(browse.error || add.error) && <Alert tone="error">{(browse.error ?? add.error)?.message}</Alert>}
      {browse.isPending && <p>{t("common.loading")}</p>}
      <fieldset disabled={add.isPending} className="my-3 max-h-72 overflow-auto divide-y">
        {browse.data?.parent != null && <Button onClick={() => move(browse.data!.parent!)}>..</Button>}
        {browse.data?.entries.filter(e => e.kind !== "cue").map(e => {
          const overlap = roots.some(r => !r || r === e.path || e.path.startsWith(r + "/") || r.startsWith(e.path + "/"));
          return <div key={e.path} className="flex items-center justify-between gap-2 py-2 text-sm">
            <label className="break-all"><input type="radio" name="append" disabled={overlap || !!e.error}
              checked={choice?.path === e.path} onChange={() => { select(e); add.reset(); }} /> {e.name}</label>
            {overlap && <span className="text-xs">{t("append.overlap")}</span>}
            {e.kind === "folder" && e.has_subdirs && <Button size="sm" onClick={() => move(e.path)}>{t("append.browse")}</Button>}
          </div>;
        })}
      </fieldset>
      {choice && <p className="break-all">{choice.path} · {t("count.track", { n: choice.flac_count })}{choice.capped && "+"} · {fmtSize(choice.size ?? 0)}</p>}
      {(choice?.kind === "zip" || roots.some(r => r.toLowerCase().endsWith(".zip"))) && <Alert tone="info">{t("be.workspace.mixed_keep")}</Alert>}
    </Dialog>
  </>;
}
