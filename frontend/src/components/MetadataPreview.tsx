import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { ReviewCommit } from "../api/types";
import { useT } from "../i18n";
import { Loading } from "./ui/QueryState";

const display = (values: string[]) => values.join(" · ") || "—";

export function MetadataPreview({ albumId, body }: { albumId: number; body: ReviewCommit }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const query = useQuery({
    queryKey: ["metadata-preview", albumId, body],
    queryFn: ({ signal }) => api.metadataPreview(albumId, body, signal),
    enabled: open && !!body.revision,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
  const result = query.data;
  return (
    <details className="my-2 rounded-panel border p-3 text-sm" onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="metadata-preview">
      <summary className="cursor-pointer font-medium">{t("reviewPlan.preview")}</summary>
      {query.isLoading && <Loading />}
      {query.error && <p role="alert">{query.error.message}</p>}
      {result && <div className="mt-2 max-h-80 space-y-3 overflow-auto [overflow-wrap:anywhere]">
        {body.cover && <p>{t("reviewPlan.fronts")} · {result.fronts}</p>}
        {!!result.rows.length && <>
          <p>{t("reviewPlan.hint")}</p>
          <table className="w-full table-fixed text-left text-xs">
            <thead><tr><th>#</th><th>{t("reviewPlan.before")}</th><th>{t("reviewPlan.draft")}</th><th>{t("reviewPlan.rules")}</th></tr></thead>
            <tbody>{result.rows.map((r) =>
              <tr className="border-t align-top" key={r.track_id + r.tag}>
                <th className="p-1 text-left">{r.position + 1} · {r.tag}</th>
                <td>{display(r.before)}</td><td>{display(r.draft)}</td>
                <td className={JSON.stringify(r.draft) !== JSON.stringify(r.rules) ? "font-bold text-amber-700 dark:text-amber-300" : ""}>{display(r.rules)}</td>
              </tr>)}</tbody>
          </table>
          {result.destinations.filter((d) => d.enabled).map((d) =>
            <details key={d.profile_id + d.format}>
              <summary className="cursor-pointer font-medium">{d.profile} · {t.msg(d.label)}</summary>
              {!d.outputs.length && <p>{t("reviewPlan.incompatible")}</p>}
              {d.outputs.map((out) => <div key={out.track_ids.join(",")} className="border-t py-1 text-xs">
                <b>{t("count.track", { n: out.track_ids.length })}</b>
                {out.error && <p>{t.msg(out.error)}</p>}
                {Object.entries(out.tags).map(([k, v]) => <p key={k}>{k} · {display(v)}</p>)}
              </div>)}
            </details>)}
        </>}
      </div>}
    </details>
  );
}
