import { useCheck } from "../api/reviews";
import type { api } from "../api/client";
import { useT, type MsgText } from "../i18n";
import { Button } from "./ui/Button";

const labels = { same: "export.analysis_same", different: "export.analysis_different", unknown: "export.analysis_unknown" } as const;

type Result = { destination: string; path: string; state: "same" | "different" | "unknown"; reason: MsgText };

export function ConflictAnalysis(props: {
  input: Parameters<typeof api.exportPlan>[0]; token: string; count: number;
} | { shared: string }) {
  const t = useT();
  const { running, rows, error, start, stop, data } = useCheck<Result>(
    "api/export/plan/conflicts?background=true", "input" in props ? { ...props.input, token: props.token } : undefined,
    "shared" in props ? props.shared : undefined);
  const count = "count" in props ? props.count : data?.total ?? 0;
  return <div className="space-y-2">
    {running ? <Button size="sm" disabled={!stop} onClick={stop}>{t("export.stopAnalysis")}</Button>
      : "input" in props && <Button size="sm" onClick={start}>{t("export.analyzeConflicts")}</Button>}
    {(running || rows.length > 0) && <span className="ml-2" role="status">{rows.length} / {count}</span>}
    {error && <p role="alert">{error}</p>}
    {rows.length > 0 && <ul className="max-h-60 overflow-auto">
      {rows.map((row) => <li key={row.destination + "/" + row.path}>
        <code>{row.destination} / {row.path}</code> · {t(labels[row.state])} {row.reason && t.msg(row.reason)}
      </li>)}
    </ul>}
  </div>;
}
