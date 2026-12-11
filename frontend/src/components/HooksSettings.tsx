import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Terminal } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useFormGuard } from "../hooks/useUnsaved";
import { type Destination, type HookSetting, type HooksView, destLabel } from "../api/types";
import { useT } from "../i18n";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Spinner } from "./ui/Spinner";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Row = Omit<HookSetting, "available"> & { known: boolean; available: boolean };

/** One row per script found in the folder, plus the stored ones whose script disappeared. */
function rowsOf(view: HooksView): Row[] {
  const stored = new Map(view.hooks.map((h) => [h.script, h]));
  const names = [...new Set([...view.scripts, ...view.hooks.map((h) => h.script)])].sort();
  return names.map((script) => {
    const h = stored.get(script);
    return {
      script,
      enabled: h?.enabled ?? false,
      destinations: h?.destinations ?? view.destinations,
      timeout: h?.timeout ?? view.default_timeout,
      automatic: h?.automatic ?? true,
      known: !!h,
      available: view.scripts.includes(script),
    };
  });
}

function HookRow({ row, view, onChange }: { row: Row; view: HooksView; onChange: (p: Partial<Row>) => void }) {
  const t = useT();
  const toggleDest = (d: Destination) =>
    onChange({ destinations: view.destinations.filter((x) => (x === d ? !row.destinations.includes(d) : row.destinations.includes(x))) });
  return (
    <div className="space-y-2 rounded border border-zinc-200 p-3 dark:border-zinc-800" data-testid={`hook-${row.script}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Terminal size={16} aria-hidden className="text-zinc-500 dark:text-zinc-400" />
        <span className="font-mono text-sm font-semibold">{row.script}</span>
        {!row.available && <Badge tone="warn">{t("hooks.notFound")}</Badge>}
        <label className="ml-auto flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={row.enabled}
            disabled={!row.available && !row.enabled}
            onChange={(e) => onChange({ enabled: e.target.checked })}
            data-testid={`hook-enabled-${row.script}`}
            aria-label={t("hooks.enableNamed", { name: row.script })}
          />
          {t("settings.enabled")}
        </label>
      </div>
      {row.enabled && (
        <div className="space-y-2">
          <fieldset>
            <legend className="mb-1 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("hooks.destinations")}</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {view.destinations.map((d) => (
                <label key={d} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={row.destinations.includes(d)} onChange={() => toggleDest(d)} data-testid={`hook-dest-${row.script}-${d}`} />
                  {destLabel(d)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <label className="flex items-center gap-2 text-sm">
              {t("hooks.timeout")}
              <input
                className="input w-24 tabular-nums"
                type="number"
                min={1}
                max={view.max_timeout}
                value={row.timeout}
                onChange={(e) => onChange({ timeout: Math.max(1, Math.min(view.max_timeout, Math.round(Number(e.target.value)) || view.default_timeout)) })}
                data-testid={`hook-timeout-${row.script}`}
              />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={row.automatic} onChange={(e) => onChange({ automatic: e.target.checked })} data-testid={`hook-auto-${row.script}`} />
              {t("hooks.automaticRuns")}
            </label>
          </div>
        </div>
      )}
    </div>
  );
}

/** Command after export (DESIGN 17.10): the UI only lists the scripts the administrator placed on the host. */
export function HooksSettingsPanel() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["hooks"], queryFn: api.hooks });
  const [rows, setRows] = useState<Row[]>([]);
  useEffect(() => {
    if (q.data) setRows(rowsOf(q.data));
  }, [q.data]);
  const save = useMutation({
    meta: { inline: true },
    mutationFn: () =>
      api.saveHooks(rows.filter((r) => r.enabled || r.known).map(({ script, enabled, destinations, timeout, automatic }) => ({ script, enabled, destinations, timeout, automatic }))),
    onSuccess: (v) => {
      toast(t("hooks.saved"));
      qc.setQueryData(["hooks"], v);
    },
  });
  const dirty = !!q.data && JSON.stringify(rows) !== JSON.stringify(rowsOf(q.data));
  useFormGuard({
    id: "hooks",
    label: t("hooks.title"),
    dirty,
    saving: save.isPending,
    valid: true,
    save: () => save.mutateAsync(),
    discard: () => q.data && setRows(rowsOf(q.data)),
  });
  if (!q.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );
  const view = q.data;
  return (
    <div className="space-y-3" data-testid="hooks-settings">
      <Alert tone="info">{t.rich("hooks.intro", { dir: <code>{view.dir}</code> })}</Alert>
      {view.refused && <Alert tone="warn">{t("hooks.rootWarning")}</Alert>}
      {rows.length === 0 ? (
        <div className="card space-y-1 p-4 text-sm text-zinc-600 dark:text-zinc-400" data-testid="hooks-empty">
          <p className="font-medium text-zinc-800 dark:text-zinc-200">{t("settingsSec.hooksEmptyTitle")}</p>
          <p>{t("settingsSec.hooksEmptyText")}</p>
          <p>{t.rich("hooks.noScripts", { dir: <code>{view.dir}</code> })}</p>
        </div>
      ) : (
        <div className="space-y-2">
          {rows.map((r) => (
            <HookRow key={r.script} row={r} view={view} onChange={(p) => setRows((xs) => xs.map((x) => (x.script === r.script ? { ...x, ...p } : x)))} />
          ))}
          {save.error && <Alert tone="error">{errMsg(save.error)}</Alert>}
        </div>
      )}
    </div>
  );
}
