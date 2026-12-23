import { LibraryMissing } from "./LibraryMissing";
import { useMemo, useRef, useState, useEffect } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type Finding = Awaited<ReturnType<typeof api.libraryInspect>>["items"][number];

export function LibraryInspection() {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [checked, setChecked] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [rows, setRows] = useState<Finding[]>([]);
  const [limit, setLimit] = useState(100);
  const job = useRef<AbortController | null>(null);
  useEffect(() => () => job.current?.abort(), []);
  const groups = useMemo(() => {
    const byKey = new Map<string, string[]>();
    for (const item of rows) {
      if (!item.duplicate) continue;
      if (!byKey.has(item.duplicate)) byKey.set(item.duplicate, []);
      byKey.get(item.duplicate)!.push(item.path);
    }
    return [...byKey.values()];
  }, [rows]);
  const missing = rows.filter(r => !r.available);
  async function check() {
    const controller = new AbortController();
    job.current = controller;
    setError("");
    setChecked(0);
    setRows([]);
    setLimit(100);
    setRunning(true);
    let cursor: number | null = 0;
    const items: Finding[] = [];
    try {
      while (cursor !== null) {
        const batch: Awaited<ReturnType<typeof api.libraryInspect>> = await api.libraryInspect(cursor, controller.signal);
        if (controller.signal.aborted) return;
        items.push(...batch.items);
        setChecked(n => n + batch.checked);
        cursor = batch.cursor;
      }
      setRows(items);
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      if (job.current === controller) setRunning(false);
    }
  }
  function close() {
    job.current?.abort();
    setOpen(false);
  }
  return <>
    <Button size="sm" onClick={() => { setOpen(true); void check(); }}>{t("inspection.open")}</Button>
    {open && <Dialog open size="lg" title={t("inspection.open")} onClose={close}
      footer={<Button onClick={close}>{t(running ? "common.stop" : "common.close")}</Button>}>
      <p className="text-sm">{t("inspection.help")}</p>
      <p role="status">{t("inspection.count", { n: checked })} {running && t("common.loading")}</p>
      {error && <p role="alert">{error}</p>}
      {!running && !error && <div className="space-y-2 break-all text-sm">
        <h3 className="font-semibold">{t("inspection.offline", { n: missing.length })}</h3>
        {!!missing.length && <LibraryMissing scope="tracks" ids={missing.map(row => row.id)} onRemoved={() => void check()} />}
        {missing.slice(0, limit).map(row => <p key={row.id}>{row.path}</p>)}
        <h3 className="font-semibold">{t("inspection.copies", { n: groups.length })}</h3>
        {groups.slice(0, limit).map(group => <div key={group[0]} className="card p-2">
          {group.map(path => <p key={path}>{path}</p>)}
        </div>)}
        {Math.max(groups.length, missing.length) > limit &&
          <Button size="sm" onClick={() => setLimit(limit + 100)}>{t("inspection.more")}</Button>}
      </div>}
    </Dialog>}
  </>;
}
