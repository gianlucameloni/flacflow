import { LibraryMissing } from "./LibraryMissing";
import { useMemo, useState } from "react";
import { useCheck } from "../api/reviews";
import type { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

type Finding = Awaited<ReturnType<typeof api.libraryInspect>>["items"][number];

export function LibraryInspection({ shared, onClose }: { shared?: string; onClose?: () => void } = {}) {
  const t = useT();
  const [open, setOpen] = useState(!!shared);
  const [limit, setLimit] = useState(100);
  const { running, rows, data, error, start, stop } = useCheck<Finding>("api/library/inspection", undefined, shared);
  const checked = data?.done ?? 0;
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
  function check() {
    setLimit(100);
    setOpen(true);
    start();
  }
  function close() {
    setOpen(false);
    onClose?.();
  }
  return <>
    {!shared && <Button size="sm" onClick={check}>{t("inspection.open")}</Button>}
    {open && <Dialog open size="lg" title={t("inspection.open")} onClose={close}
      footer={<>{running && <Button disabled={!stop} onClick={stop}>{t("common.stop")}</Button>}<Button onClick={close}>{t("common.close")}</Button></>}>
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
