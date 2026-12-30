import { ExportHint, exportHints } from "../ExportHint";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useMemo, useRef, useState } from "react";
import type { Matrix, RuleMode } from "../../api/normalization";
import type { Tags, TrackView } from "../../api/types";
import { lookup } from "../../grid/tags";
import { useT } from "../../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";

type Destination = Matrix["destinations"][number];
type Output = Destination["outputs"][number];
type Row = { track: TrackView; before: Tags; after: Tags; output?: Output };
const clean = (tags: Tags) => Object.fromEntries(Object.entries(tags).map(([k, v]) => [k.toUpperCase(), v]));
const equal = (a?: string[], b?: string[]) => JSON.stringify(a ?? []) === JSON.stringify(b ?? []);
const differs = (row: Row, key: string) => !equal(row.before[key], row.after[key]);
const keysOf = (row: Row) => [...new Set([...Object.keys(row.after), ...Object.keys(row.before)])];
const columns = ["TITLE", "TITLE_INTL", "ARTIST", "ARTIST_INTL", "ARTISTS", "ARTISTS_INTL", "COMPOSER"];
const first = [
  "ALBUM",
  "ALBUM_INTL",
  "ALBUM_ORIGINAL",
  "ALBUMARTIST",
  "ALBUMARTIST_INTL",
  "ALBUMARTIST_ORIGINAL",
  "ALBUMARTISTS",
  "ALBUMARTISTS_INTL",
  "DATE",
];
export function ruleImpact(data: Matrix) {
  return data.tracks.flatMap(({ id, before, after, rules }) => {
    const current = clean(before), draft = clean(after), next = clean(rules);
    return [...new Set([...Object.keys(next), ...Object.keys(draft)])]
      .filter(key => !equal(draft[key], next[key]))
      .map(key => ({ id, key, draft: draft[key], next: next[key], overlap: !equal(current[key], draft[key]) }));
  });
}
// Included rules form the baseline. Only fields touched by both stages are overrides.
// Include a guide choice returning to the workspace value, even when the net diff is empty.
function overrides(data: Matrix) {
  return data.tracks.flatMap(({ id, before, rules, after }) => {
    const current = clean(before), baseline = clean(rules), final = clean(after);
    return [...new Set([...Object.keys(current), ...Object.keys(baseline)])]
      .filter(key => !equal(current[key], baseline[key]) && !equal(baseline[key], final[key]))
      .map(key => ({ id, key, baseline: baseline[key], final: final[key] }));
  });
}
function byTrack(dest?: Destination) {
  const result = new Map<number, Output>();
  for (const output of dest?.outputs ?? []) for (const id of output.track_ids) result.set(id, output);
  return result;
}
function Values({ values }: { values?: string[] }) {
  return !values?.length ? (
    <>—</>
  ) : values.length === 1 ? (
    <span className="whitespace-pre-wrap">{values[0]}</span>
  ) : (
    <span className="flex flex-wrap gap-1">
      {values.map((v, i) => (
        <span
          key={i}
          className="rounded-chip bg-indigo-100 px-2 py-1 text-xs text-indigo-900 dark:bg-indigo-950 dark:text-indigo-100"
        >
          {v}
        </span>
      ))}
    </span>
  );
}
export function numberOf(track: TrackView) {
  const disc = lookup(track.tags, "DISCNUMBER")?.[0] ?? track.suggested_disc;
  return (disc ? disc + " · " : "") + (lookup(track.tags, "TRACKNUMBER")?.[0] ?? track.position + 1);
}
function Messages({ output }: { output?: Output }) {
  const t = useT();
  return (
    <>
      {output?.error && <p role="alert">{t.msg(output.error)}</p>}
      {output?.loss_codes?.map((code) => (
        <p className="text-amber-700 dark:text-amber-300" key={code}>
          {t(`metadata.loss.${code}`)}
        </p>
      ))}
    </>
  );
}

function Rows({ rows, keys, inspect, hints }: { hints?: ReturnType<typeof exportHints>; rows: Row[]; keys: string[]; inspect: (row: Row) => void }) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const virtual = useVirtualizer({
    count: rows.length,
    getScrollElement: () => box.current,
    estimateSize: () => 58,
    overscan: 8,
    enabled: rows.length > 60,
  });
  const items = rows.length > 60 ? virtual.getVirtualItems() : rows.map((_, index) => ({ index, start: 0, end: 0 }));
  const pad = (height: number) =>
    height > 0 ? (
      <tr aria-hidden>
        <td style={{ height, padding: 0 }} colSpan={keys.length + 1} />
      </tr>
    ) : null;
  return (
    <div ref={box} className="norm-table norm-scroll">
      <table aria-label={t("norm.tracks")} aria-rowcount={rows.length + 1}>
        <thead>
          <tr>
            <th>#</th>
            {keys.map((k) => (
              <th key={k}>{k}<ExportHint field={k} summary={hints?.get(k)} /></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {pad(items[0]?.start ?? 0)}
          {items.map(({ index }) => {
            const row = rows[index]!;
            return (
              <tr
                key={row.track.id}
                data-index={index}
                aria-rowindex={index + 2}
                ref={rows.length > 60 ? virtual.measureElement : undefined}
                onClick={() => inspect(row)}
                className="cursor-pointer hover:bg-indigo-500/10"
              >
                <td>
                  <button className="link whitespace-nowrap" aria-label={t("norm.inspect", { n: numberOf(row.track) })}>
                    {numberOf(row.track)} ›
                  </button>
                  {row.output?.error || row.output?.loss_codes?.length ? <span className="text-amber-500"> ⚠</span> : null}
                </td>
                {keys.map((k) => (
                  <td className={differs(row, k) ? "norm-delta" : ""} key={k}>
                    <Values values={row.after[k]} />
                  </td>
                ))}
              </tr>
            );
          })}
          {pad(virtual.getTotalSize() - (items.at(-1)?.end ?? 0))}
        </tbody>
      </table>
    </div>
  );
}

export function MatrixReview({
  data, tracks, albumKeys, includeRules = false,
}: {
  data: Matrix; tracks: TrackView[]; albumKeys: string[]; includeRules?: RuleMode;
}) {
  const t = useT();
  const [view, setView] = useState(-1);
  const [disc, setDisc] = useState("");
  const [only, setOnly] = useState(false);
  const [visible, setVisible] = useState<Record<number, string[]>>({});
  const [detail, setDetail] = useState<number>();
  const dest = data.destinations[view];
  const hints = useMemo(() => dest ? undefined : exportHints(data), [data, dest]);
  const rows = useMemo(() => {
    const before = byTrack(data.before[view]),
      after = byTrack(dest);
    const local = new Map(data.tracks.map((tr) => [tr.id, tr]));
    return tracks.flatMap((track) => {
      const source = local.get(track.id);
      if (!source) return [];
      const output = after.get(track.id);
      return [
        {
          track,
          before: clean(dest ? (before.get(track.id)?.tags ?? {}) : source.before),
          after: clean(dest ? (output?.tags ?? {}) : source.after),
          output,
        },
      ];
    });
  }, [data, dest, view, tracks]);
  const all = [...new Set(rows.flatMap(keysOf))];
  const shared = [...new Set([...first, ...albumKeys, ...all])].filter(
    (k) =>
      all.includes(k) &&
      ![
        "TITLE",
        "TITLE_INTL",
        "TITLE_ORIGINAL",
        "ARTIST",
        "ARTISTS",
        "ARTISTS_INTL",
        "ARTIST_INTL",
        "ARTIST_ORIGINAL",
        "TRACKNUMBER",
        "ISRC",
        "DISCNUMBER",
      ].includes(k) &&
      rows.every((r) => equal(r.before[k], rows[0]?.before[k]) && equal(r.after[k], rows[0]?.after[k])),
  );
  const variable = [...new Set([...columns, ...all])].filter((k) => all.includes(k) && !shared.includes(k));
  const hasIntlValues = rows.some((r) =>
    ["TITLE_INTL", "TITLE_ORIGINAL", "ARTIST_INTL", "ARTISTS_INTL", "ARTIST_ORIGINAL"].some(
      (k) => r.before[k]?.length || r.after[k]?.length,
    ),
  );
  const defaultCols = hasIntlValues ? columns : columns.filter((k) => !k.endsWith("_INTL"));
  const keys = variable.filter(
    (k) => k === "TITLE" || (visible[view]?.includes(k) ?? (defaultCols.includes(k) || rows.some((r) => differs(r, k)))),
  );
  const discOf = (r: Row) => String(lookup(r.track.tags, "DISCNUMBER")?.[0] ?? r.track.suggested_disc ?? 1);
  const discs = [...new Set(rows.map(discOf))];
  const list = rows.filter((r) => (!disc || discOf(r) === disc) && (!only || variable.some((k) => differs(r, k))));
  const index = list.findIndex((r) => r.track.id === detail);
  const selected = list[index];
  const head = rows[0];
  const rules = useMemo(() => includeRules ? [] : ruleImpact(data), [data, includeRules]);
  const changes = useMemo(() => includeRules ? overrides(data) : [], [data, includeRules]);
  const overlap = [...new Set(rules.filter(change => change.overlap).map(change => change.key))];
  const numbers = new Map(tracks.map(track => [track.id, numberOf(track)]));
  const label = (d: Destination) => d.profile + " · " + t.msg(d.label);
  return (
    <section className="space-y-4" data-testid="norm-matrix">
      <div className="flex flex-wrap items-end gap-4 border-b border-zinc-500/30 pb-3">
        <div>
          <small>{t("norm.changes")}</small>
          <div>
            <Button aria-pressed={!dest} variant={dest ? "ghost" : "primary"} onClick={() => setView(-1)}>
              {t("common.workspace")}
            </Button>
          </div>
        </div>
        {!!data.destinations.length && (
          <div className="border-l border-zinc-500/40 pl-4">
            <small>{t("norm.exports")}</small>
            <div className="flex flex-wrap gap-1">
              {data.destinations.map((d, i) => (
                <Button
                  key={i}
                  aria-pressed={i === view}
                  variant={view === i ? "primary" : "ghost"}
                  onClick={() => setView(i)}
                >
                  {label(d)}
                </Button>
              ))}
            </div>
          </div>
        )}
      </div>
      {!dest && includeRules && (
        <div className="norm-card space-y-2 text-sm" data-testid="norm-combined">
          <p>{t("norm.combined")}</p>
          {!!changes.length && (
            <details data-testid="norm-rule-overrides">
              <summary className="font-medium">
                {t("norm.overrides")} · {[...new Set(changes.map(change => change.key))].join(", ")} ({changes.length})
              </summary>
              <div className="norm-table mt-2 max-h-64">
                <table>
                  <thead>
                    <tr>
                      <th>#</th><th>{t("norm.field")}</th><th>{t("norm.fromRules")}</th><th>{t("norm.finalValue")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {changes.map(({ id, key, baseline, final }) => (
                      <tr key={id + ":" + key}>
                        <td>{numbers.get(id)}</td><th scope="row">{key}</th>
                        <td><Values values={baseline} /></td>
                        <td className="norm-delta"><Values values={final} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </div>
      )}
      {!dest && !!rules.length && (
        <div className="space-y-1 rounded-panel border border-zinc-500/30 p-3 text-sm" data-testid="norm-rule-impact">
          {!!overlap.length && <p className="font-semibold text-amber-800 dark:text-amber-300">{t("guide.overlap", { tags: overlap.join(", ") })}</p>}
          <details>
            <summary className="cursor-pointer">
              {t("guide.preview")} · {[data.rules_provider?.name, data.rules_provider?.use_common && t("be.label.pipeline_common")].filter(Boolean).join(" + ")}
              {data.rules_provider?.source === "suggested" && ` · ${t("guide.suggested")}`} ({rules.length})
            </summary>
            <p className="my-2">{t("norm.rulesHint")}</p>
            <div className="max-h-64 overflow-auto">
              {rules.map(({ id, key, draft, next }) => (
                <div className="grid grid-cols-[4em_1fr_2fr_auto_2fr] gap-2 border-t border-zinc-500/20 py-1 [overflow-wrap:anywhere]" key={id + ":" + key}>
                  <span>{numbers.get(id)}</span><strong>{key}</strong>
                  <span><Values values={draft} /></span> → <span><Values values={next} /></span>
                </div>
              ))}
            </div>
          </details>
        </div>
      )}
      {dest && !dest.outputs.length ? (
        <p role="alert">{t("reviewPlan.incompatible")}</p>
      ) : (
        <>
          {dest && <p>{t(includeRules ? "norm.combinedExport" : "norm.simulated")}</p>}
          {rows.some((r) => r.output?.error || r.output?.loss_codes?.length) && <p role="status">{t("norm.loss")}</p>}
          {head && !!shared.length && (
            <>
              <h3>{t("norm.shared")}</h3>
              <div className="norm-table">
                <table>
                  <thead>
                    <tr>
                      <th>{t("norm.field")}</th>
                      <th>{t("reviewPlan.before")}</th>
                      <th>{dest ? label(dest) : t("norm.after")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shared.map((k) => (
                      <tr key={k}>
                        <th>{k}<ExportHint field={k} summary={hints?.get(k)} /></th>
                        <td>
                          <Values values={head.before[k]} />
                        </td>
                        <td className={differs(head, k) ? "norm-delta" : ""}>
                          <Values values={head.after[k]} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="mr-auto">
              {t("norm.tracks")} · {list.length}/{rows.length}
            </h3>
            {discs.length > 1 && (
              <label>
                {t("builder.disc")}{" "}
                <select className="input" value={disc} onChange={(e) => setDisc(e.target.value)}>
                  <option value="">{t("common.all")}</option>
                  {discs.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> {t("norm.only")}
            </label>
            <details className="relative">
              <summary className="btn cursor-pointer">{t("norm.columns")}</summary>
              <div className="absolute right-0 z-10 max-h-64 overflow-auto rounded-control border bg-white p-3 shadow-xl dark:bg-zinc-900">
                {variable.map((k) => (
                  <label key={k} className="block whitespace-nowrap py-1">
                    <input
                      type="checkbox"
                      checked={keys.includes(k)}
                      disabled={k === "TITLE"}
                      onChange={(e) =>
                        setVisible({ ...visible, [view]: e.target.checked ? [...keys, k] : keys.filter((v) => v !== k) })
                      }
                    />{" "}
                    {k}
                  </label>
                ))}
              </div>
            </details>
          </div>
          {list.length ? (
            <Rows hints={hints} key={String(only) + view + "-" + disc} rows={list} keys={keys} inspect={(r) => setDetail(r.track.id)} />
          ) : (
            <p>{t("norm.empty")}</p>
          )}
          <p className="text-xs">{t("norm.inspectHint")}</p>
          <Dialog
            open={!!selected}
            onClose={() => setDetail(undefined)}
            className="norm-drawer"
            testId="norm-detail"
            title={selected?.track.filename}
            subtitle={dest ? label(dest) : t("common.workspace")}
            footer={
              <>
                <Button disabled={index <= 0} onClick={() => setDetail(list[index - 1]?.track.id)}>
                  ← {t("norm.back")}
                </Button>
                <Button disabled={index >= list.length - 1} onClick={() => setDetail(list[index + 1]?.track.id)}>
                  {t("norm.next")} →
                </Button>
                <Button onClick={() => setDetail(undefined)}>{t("common.close")}</Button>
              </>
            }
          >
            {selected && (
              <>
                <Messages output={selected.output} />
                {keysOf(selected).map((k) => (
                  <div key={k} className="border-b border-zinc-500/30 pb-3 wrap-anywhere">
                    <small>{k}</small>
                    <div className={differs(selected, k) ? "norm-delta" : ""}>
                      <Values values={selected.after[k]} />
                    </div>
                    {differs(selected, k) && (
                      <small>
                        {t("reviewPlan.before")} · <Values values={selected.before[k]} />
                      </small>
                    )}
                  </div>
                ))}
              </>
            )}
          </Dialog>
        </>
      )}
    </section>
  );
}
