import { useMemo, useState } from "react";
import type { AlbumDiff, RuleTrace, TrackDiff } from "../api/types";
import { ruleTypeLabel } from "../lib";
import { useT } from "../i18n";
import { filters, groupDiff, totals, type DiffGroup, type Filter } from "./pipelineDiff";

const operations = {
  added: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-300",
  changed: "bg-indigo-100 text-indigo-900 dark:bg-indigo-950 dark:text-indigo-300",
  removed: "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-300",
  pictures: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-300",
};
const muted = "text-zinc-600 dark:text-zinc-400";

function Values({ values }: { values: string[] }) {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-1">
      {(values.length ? values : [""]).map((v, i) => (
        <span
          key={i}
          className={`whitespace-pre-wrap [overflow-wrap:anywhere] ${values.length > 1 ? "rounded border border-current/20 px-1.5 py-0.5" : ""}`}
        >
          {v || t("workspace.emptyParen")}
        </span>
      ))}
    </div>
  );
}

function Pictures({ items }: { items: NonNullable<TrackDiff["pictures"]>["before"] }) {
  const t = useT();
  if (!items.length) return <span className={muted}>{t("pipeDiff.absent")}</span>;
  return (
    <details>
      <summary className="cursor-pointer">
        {t("workspace.covers")} · {items.length}
      </summary>
      {items.map((item, i) => (
        <p key={i} className="mt-1 text-xs">
          {t("pipeDiff.pictureType", { type: item.type })} · <code>{item.hash}</code>
        </p>
      ))}
    </details>
  );
}

function ChangeRow({ group, rules }: { group: DiffGroup; rules: RuleTrace[] }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { kind, tracks } = group;
  const entry = group.kind === "pictures" ? null : group.entry;
  const rename = entry?.old_key && entry.old_key !== entry.key;
  const same = entry && JSON.stringify(entry.old) === JSON.stringify(entry.new);
  const label = entry?.key ?? t("workspace.covers");
  const count = t("count.track", { n: tracks.length });
  return (
    <>
      <tr
        data-testid="pipeline-change"
        className="max-sm:grid max-sm:grid-cols-2 border-t border-zinc-200 align-top hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-800/60"
      >
        <th scope="row" className="font-normal">
          <strong className="block font-mono text-xs">
            {rename && (
              <>
                <s>{entry.old_key}</s> →{" "}
              </>
            )}
            {label}
          </strong>
          <button
            type="button"
            className="link py-1 text-xs"
            aria-expanded={open}
            aria-label={label + " · " + count}
            onClick={() => setOpen(!open)}
          >
            {count} <span aria-hidden>{open ? "▴" : "▾"}</span>
          </button>
          {tracks.length === 1 && <small className={`block ${muted}`}>{tracks[0]!.tracknumber || tracks[0]!.filename}</small>}
        </th>
        <td>
          {group.kind === "pictures" ? (
            <Pictures items={group.pictures.before} />
          ) : kind === "added" ? (
            <span className={muted}>{t("pipeDiff.absent")}</span>
          ) : (
            <Values values={group.entry.old} />
          )}
        </td>
        <td
          className={
            kind === "removed"
              ? "text-rose-800 dark:text-rose-300"
              : kind === "added"
                ? "text-emerald-800 dark:text-emerald-300"
                : "text-indigo-800 dark:text-indigo-300"
          }
        >
          {group.kind === "pictures" ? (
            <Pictures items={group.pictures.after} />
          ) : kind === "removed" ? (
            t("pipeDiff.deleted")
          ) : (
            <Values values={group.entry.new} />
          )}
        </td>
        <td className="max-sm:col-start-2 max-sm:row-start-1 max-sm:text-right">
          <span className={`inline-block rounded-md px-2 py-1 text-xs font-medium ${operations[kind]}`}>
            {rename ? t(same ? "pipeDiff.rename" : "pipeDiff.renameAndChange") : t(`pipeDiff.op.${kind}`)}
          </span>
        </td>
      </tr>
      {!!rules.length && (
        <tr className="bg-indigo-50/60 dark:bg-indigo-950/30 max-sm:block">
          <td className="text-xs max-sm:block" colSpan={4}>
            {rules.map((r) => r.position + ". " + ruleTypeLabel({ type: r.rule_type, label: r.rule_type })).join(" → ")}
          </td>
        </tr>
      )}
      {open && (
        <tr className="max-sm:block bg-zinc-50 dark:bg-zinc-800/60">
          <td className="max-sm:block" colSpan={4}>
            <ul className="space-y-1.5 text-xs">
              {tracks.map((tr) => (
                <li key={tr.track_id}>
                  <span className="mr-2 font-mono">{tr.tracknumber || "#" + tr.track_id}</span>
                  {tr.title}
                  <span className={`ml-2 ${muted}`}>{tr.rel_path || tr.filename}</span>
                </li>
              ))}
            </ul>
          </td>
        </tr>
      )}
    </>
  );
}

export function DiffTable({ album, showTrace }: { album: AlbumDiff; showTrace?: boolean }) {
  const t = useT();
  const [filter, setFilter] = useState<Filter>("all");
  const { counts, groups } = useMemo(() => groupDiff(album), [album]);
  // Index the same track and tag pair. A field can be changed by different rules on different tracks.
  const byTrack = useMemo(() => {
    const index = new Map<string, RuleTrace[]>();
    if (showTrace)
      for (const rule of album.rule_trace ?? [])
        for (const track of rule.tracks)
          for (const entry of track.tags) {
            const key = track.track_id + ":" + entry.key.toUpperCase();
            const list = index.get(key) ?? [];
            list.push(rule);
            index.set(key, list);
          }
    return index;
  }, [album, showTrace]);
  const rulesFor = (group: DiffGroup) => {
    if (!showTrace || group.kind === "pictures") return [];
    const key = ":" + group.entry.key.toUpperCase();
    const matching = new Set(group.tracks.flatMap((tr) => byTrack.get(tr.track_id + key) ?? []));
    return [...matching].sort((a, b) => a.position - b.position);
  };
  const { tags, pictures } = totals([album]);
  const removedIds = new Set(
    groups.flatMap((g) =>
      g.kind === "removed" && /^(?:BARCODE|EAN|UPC|CATALOGNUMBER|ISRC|MUSICBRAINZ_.*ID|DISCOGS_.*ID)$/i.test(g.entry.key)
        ? [g.entry.key]
        : [],
    ),
  );
  const active = counts[filter] ? filter : "all";
  const list = groups.filter((g) => active === "all" || g.kind === active);
  if (!groups.length) return <p className={`text-sm ${muted}`}>{t("common.noChanges")}</p>;
  return (
    <>
      {!!removedIds.size && (
        <p className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-300">
          <span>
            {t("pipeDiff.identifierWarning")} <strong>{[...removedIds].join(", ")}</strong>
          </span>
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm">
          <strong>{t("pipeDiff.groups", { n: counts.all })}</strong>
          {tags > 0 && " · " + t("pipeDiff.tags", { n: tags })}
          {pictures > 0 && " · " + t("pipeDiff.images", { n: pictures })}
        </p>
        <div
          role="group"
          aria-label={t("pipeDiff.filter")}
          className="flex flex-wrap gap-1 rounded-panel bg-zinc-100 p-1 dark:bg-zinc-950"
        >
          {filters.map(
            (f) =>
              counts[f] > 0 && (
                <button
                  key={f}
                  type="button"
                  aria-pressed={active === f}
                  onClick={() => setFilter(f)}
                  className="rounded-md px-2 py-1.5 text-xs font-medium hover:bg-zinc-200 aria-pressed:bg-white aria-pressed:text-indigo-700 aria-pressed:shadow-sm dark:hover:bg-zinc-800 dark:aria-pressed:bg-zinc-700 dark:aria-pressed:text-white"
                >
                  {t(`pipeDiff.filter.${f}`)} · {counts[f]}
                </button>
              ),
          )}
        </div>
      </div>
      <div
        className="overflow-auto rounded-panel border border-zinc-200 dark:border-zinc-700"
        tabIndex={0}
        role="region"
        aria-label={album.album_name}
      >
        <table className="max-sm:block max-sm:[&_thead]:block max-sm:[&_tbody]:block w-full table-fixed text-left text-sm [overflow-wrap:anywhere] [&_td]:p-3 [&_th]:p-3 max-sm:[&_td]:p-2 max-sm:[&_th]:p-2">
          <thead className={`bg-zinc-100 text-xs uppercase tracking-wide dark:bg-zinc-800 ${muted}`}>
            <tr className="max-sm:grid max-sm:grid-cols-2">
              <th className="w-[23%] max-sm:sr-only">{t("pipeDiff.field")}</th>
              <th>{t("pipeDiff.before")}</th>
              <th>{t("pipeDiff.after")}</th>
              <th className="w-[19%] max-sm:sr-only">{t("pipeDiff.operation")}</th>
            </tr>
          </thead>
          <tbody>
            {list.map((group) => (
              <ChangeRow key={group.id} group={group} rules={rulesFor(group)} />
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
