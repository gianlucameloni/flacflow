import { useEffect, useRef, useState } from "react";
import { api, apiHeaders, errorFromDetail } from "../api/client";
import { useT, type MsgText } from "../i18n";
import { Button } from "./ui/Button";

const labels = { same: "export.analysis_same", different: "export.analysis_different", unknown: "export.analysis_unknown" } as const;

type Result = { destination: string; path: string; state: "same" | "different" | "unknown"; reason: MsgText };

export function ConflictAnalysis({ input, token, count }: {
  input: Parameters<typeof api.exportPlan>[0]; token: string; count: number;
}) {
  const t = useT();
  const controller = useRef<AbortController | null>(null);
  const [rows, setRows] = useState<Result[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => () => controller.current?.abort(), []);

  async function start() {
    const abort = new AbortController();
    controller.current = abort;
    setRunning(true);
    setRows([]);
    setError("");
    try {
      const response = await fetch("api/export/plan/conflicts", {
        method: "POST", headers: { ...apiHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ ...input, token }), signal: abort.signal,
      });
      if (!response.ok) throw errorFromDetail(response.status, (await response.json()).detail, response.statusText);
      if (!response.body) throw new Error(t("export.analysisIncomplete"));
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      let received = 0;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (pending + value).split("\n");
        pending = lines.pop()!;
        const batch = lines.map((line) => JSON.parse(line) as Result);
        received += batch.length;
        if (!abort.signal.aborted) setRows((old) => [...old, ...batch]);
      }
      if (received !== count || pending) throw new Error(t("export.analysisIncomplete"));
    } catch (e) {
      if (!abort.signal.aborted) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (controller.current === abort) setRunning(false);
    }
  }

  return <div className="space-y-2">
    <Button size="sm" onClick={running ? () => controller.current?.abort() : start}>
      {running ? t("export.stopAnalysis") : t("export.analyzeConflicts")}
    </Button>
    {(running || rows.length > 0) && <span className="ml-2" role="status">{rows.length} / {count}</span>}
    {error && <p role="alert">{error}</p>}
    {rows.length > 0 && <ul className="max-h-60 overflow-auto">
      {rows.map((row) => <li key={row.destination + "/" + row.path}>
        <code>{row.destination} / {row.path}</code> · {t(labels[row.state])} {row.reason && t.msg(row.reason)}
      </li>)}
    </ul>}
  </div>;
}
