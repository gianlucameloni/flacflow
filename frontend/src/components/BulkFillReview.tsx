import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CloudDownload } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { api } from "../api/client";
import type { BulkFillItem } from "../api/types";
import { useBulkFillState } from "../hooks/useBulkFill";
import { toastUndoable } from "../hooks/useHistory";
import { useQuery } from "@tanstack/react-query";
import { useT } from "../i18n";
import { RT } from "./reviewTable";
import { toast } from "./Toast";
import { SOURCE_NAME, releaseLabel } from "./intlShared";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";
import { Loading } from "./ui/QueryState";

const key = (albumId: number, tag: string) => `${albumId}:${tag}`;

/**
 * Review of the bulk online fill (DESIGN 18.20): what the job found for the albums whose match is certain, grouped by
 * album (`album | tag | current | proposed | source | checkbox`), and the albums that need a look (each with a link to
 * the single-album review). Only certain values start ticked and a genre never does. Nothing is written until
 * «Apply selected»: one click, one undo.
 */
export function BulkFillReview({ open, onClose }: { open: boolean; onClose: () => void }) {
  const q = useBulkFillState();
  return <BulkDialog key={q.data?.generation} q={q} open={open} onClose={onClose} />;
}

function BulkDialog({ q, open, onClose }: { q: ReturnType<typeof useBulkFillState>; open: boolean; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const runs = useQuery({ queryKey: ["export-runs"], queryFn: api.exportRuns, gcTime: 0, enabled: open });
  const exporting = (runs.data ?? []).some((r) => r.status === "running");
  const data = q.data;
  const matched = useMemo(() => (data?.items ?? []).filter((i) => i.fields.length > 0), [data]);
  const needsLook = useMemo(() => (data?.items ?? []).filter((i) => i.status === "needs_look"), [data]);
  const recommended = useMemo(() => matched.flatMap((i) => i.fields.filter((f) => f.ticked).map((f) => key(i.album_id, f.tag))), [matched]);
  // Keep explicit decisions across progress events and the round-trip to an individual album.
  const choiceKey = ["bulk-fill-choices", data?.generation] as const;
  const [checked, updateChecked] = useState<Record<string, boolean>>(() => qc.getQueryData(choiceKey) ?? {});
  const setChecked = (values: Record<string, boolean>) => {
    updateChecked(values);
    qc.setQueryData(choiceKey, values);
  };
  const selected = matched.flatMap((i) => i.fields.filter((f) => checked[key(i.album_id, f.tag)] ?? f.ticked).map((f) => ({ item: i, f })));
  const apply = useMutation({
    mutationFn: () =>
      api.bulkFillApply(selected.map(({ item, f }) => ({ album_id: item.album_id, review_revision: item.review_revision, tag: f.tag, value: f.value, track_ids: f.track_ids, source: f.source }))),
    onSuccess: (r) => {
      void qc.invalidateQueries();
      toastUndoable(qc, r, t("bulkFill.applied", { n: r.tags_written }));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });

  const running = !!data?.running;
  const nothing = !!data && !running && matched.length === 0 && needsLook.length === 0;
  return (
    <Dialog
      enterPrimary
      open={open}
      onClose={onClose}
      size="full"
      title={t("bulkFill.title")}
      subtitle={data && data.total > 0 ? t("bulkFill.subtitle", { done: data.done, total: data.total, tags: data.tags.join(", ") }) : undefined}
      testId="bulkfill-dialog"
      busy={apply.isPending}
      footer={
        <>
          {exporting && (
            <span className="mr-auto text-xs text-amber-700 dark:text-amber-400" data-testid="bf-export-running">
              {t("onlineFill.exportRunning")}
            </span>
          )}
          <Button onClick={onClose} disabled={apply.isPending} data-testid="bf-close">
            {t("common.close")}
          </Button>
          <Button variant="primary" icon={CloudDownload} disabled={selected.length === 0 || apply.isPending || exporting} onClick={() => apply.mutate()} data-testid="bf-apply">
            {t("bulkFill.apply", { n: selected.length })}
          </Button>
        </>
      }
    >
      {q.isLoading && <Loading />}
      {q.error && <Alert tone="error">{q.error.message}</Alert>}
      {running && (
        <p className="mb-3 flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-300" role="status" data-testid="bf-running">
          <Spinner /> {t("bulkFill.running", { done: data!.done, total: data!.total })}
        </p>
      )}
      {data?.state === "cancelled" && <p className="mb-3 text-sm text-zinc-600 dark:text-zinc-300">{t("bulkFill.stopped")}</p>}
      {nothing && <p className="text-sm text-zinc-600 dark:text-zinc-300" data-testid="bf-nothing">{t("bulkFill.nothing")}</p>}

      {matched.length > 0 && (
        <section className="space-y-2" data-testid="bf-matched">
          <div className="flex flex-wrap items-center gap-2">
            <p className="mr-auto text-sm text-zinc-600 dark:text-zinc-300">{t("bulkFill.help")}</p>
            <Button size="sm" onClick={() => setChecked(Object.fromEntries(recommended.map((k) => [k, true])))} data-testid="bf-select-recommended">
              {t("bulkFill.selectRecommended")}
            </Button>
            <Button size="sm" onClick={() => setChecked(Object.fromEntries(matched.flatMap(i => i.fields.map(f => [key(i.album_id, f.tag), false]))))} data-testid="bf-clear">
              {t("bulkFill.clear")}
            </Button>
          </div>
          <div className="overflow-x-auto">
            <table className={RT.table} data-testid="bf-rows">
              <colgroup>
                <col className="w-[22%]" />
                <col className="w-28" />
                <col className="w-[20%]" />
                <col />
                <col className="w-40" />
                <col className="w-16" />
              </colgroup>
              <thead className={RT.thead}>
                <tr>
                  <th className={RT.th}>{t("bulkFill.colAlbum")}</th>
                  <th className={RT.th}>{t("onlineFill.colField")}</th>
                  <th className={RT.th}>{t("onlineFill.colCurrent")}</th>
                  <th className={RT.th}>{t("onlineFill.colProposed")}</th>
                  <th className={RT.th}>{t("onlineFill.colSource")}</th>
                  <th className={RT.th}>{t("onlineFill.colUse")}</th>
                </tr>
              </thead>
              <tbody>
                {matched.map((item) => (
                  <Fragment key={item.album_id}>
                    {item.fields.map((f, i) => (
                      <tr key={f.tag} className={`align-top ${i === 0 ? RT.groupStart : ""}`} data-testid="bf-row" data-album={item.album_id} data-tag={f.tag}>
                        <td data-cell-role="group" className={RT.td}>
                          {i === 0 && (
                            <>
                              <div className="font-medium" data-testid="bf-album">{item.album}</div>
                              <div className="text-xs text-zinc-500 dark:text-zinc-400">{item.artist}</div>
                              <Evidence item={item} />
                            </>
                          )}
                        </td>
                        <td data-cell-role="name" className="whitespace-nowrap px-3 py-2 font-mono text-xs text-zinc-600 dark:text-zinc-300">{f.tag}</td>
                        <td data-label={t("onlineFill.colCurrent")} className={RT.td}>
                          {f.current.length > 0 ? f.current.join(" / ") : <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("onlineFill.empty")}</span>}
                        </td>
                        <td data-label={t("onlineFill.colProposed")} className={`${RT.td} font-medium`} data-testid="bf-value">{f.value}</td>
                        <td data-label={t("onlineFill.colSource")} className={RT.td}>
                          <Badge className="!whitespace-normal [overflow-wrap:anywhere]" tone={f.level === "hint" ? "neutral" : "info"} data-source={f.source}>
                            {SOURCE_NAME[f.source]}
                            {f.level === "hint" ? ` · ${t("onlineFill.hint")}` : ""}
                          </Badge>
                        </td>
                        <td data-cell-role="check" className={RT.td}>
                          <input
                            type="checkbox"
                            checked={checked[key(item.album_id, f.tag)] ?? f.ticked}
                            aria-label={t("bulkFill.selectRow", { album: item.album, tag: f.tag })}
                            data-testid="bf-check"
                            onChange={(e) => setChecked({ ...checked, [key(item.album_id, f.tag)]: e.target.checked })}
                          />
                        </td>
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {needsLook.length > 0 && (
        <section className="mt-5 space-y-2" data-testid="bf-needs-look">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{t("bulkFill.needsLook", { n: needsLook.length })}</h3>
          <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
            {needsLook.map((i) => (
              <NeedsLookRow key={i.album_id} item={i} onNavigate={onClose} />
            ))}
          </ul>
        </section>
      )}
    </Dialog>
  );
}

function NeedsLookRow({ item, onNavigate }: { item: BulkFillItem; onNavigate: () => void }) {
  const t = useT();
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5" data-testid="bf-look-row" data-album={item.album_id} data-reason={item.reason ?? ""}>
      <span className="min-w-0 flex-1">
        <span className="font-medium">{item.album || `#${item.album_id}`}</span>
        {item.artist && <span className="text-zinc-500 dark:text-zinc-400"> · {item.artist}</span>}
        <Evidence item={item} />
        <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t.dyn("bulkFill.reason", item.reason ?? "no_match")}</span>
      </span>
      <Link to="/album/$albumId" params={{ albumId: String(item.album_id) }} search={{ review: "online_fill" }} className="link text-xs" onClick={onNavigate} data-testid="bf-open-album">
        {t("bulkFill.openReview")}
      </Link>
    </li>
  );
}

function Evidence({ item }: { item: BulkFillItem }) {
  const t = useT();
  return <span className="block text-xs [overflow-wrap:anywhere]">
    {item.release && <span className="block text-zinc-600 dark:text-zinc-300">{releaseLabel(item.release, true)}</span>}
    {item.errors.map((e, i) => <span key={e.source + i} className="block text-amber-700 dark:text-amber-300">{e.source} {t.msg(e.error)}</span>)}
  </span>;
}
