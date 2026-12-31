import { useState } from "react";
import type { TrackView } from "../../api/types";
import { tMsg, useT } from "../../i18n";
import { lookup } from "../../grid/tags";
import { MatchReasons, SourceChip, SOURCE_NAME } from "../intlShared";
import { Button } from "../ui/Button";
import { NameReview } from "./NameReview";
import { numberOf } from "./MatrixReview";
import { unreviewedField, optionalOffers, plainDate, selectable, selection, sourceOf, type Choices, type PickValue, type Proposal } from "./decisions";

interface Props {
  editionLabels?: string[];
  tracks: TrackView[];
  scope: Proposal["scope"] | "data";
  proposals: Proposal[];
  choices: Choices;
  setChoices: (choices: Choices) => void;
  precision: string;
}
// Keep each provider group intact, positioned at its first affected track.
export function trackRows(tracks: TrackView[], fields: Proposal[], pending: boolean) {
  const groups = new Map<number, Proposal[]>();
  const represented = new Set<number>();
  for (const p of fields) {
    const first = p.ids[0];
    if (first === undefined) continue;
    if (!groups.has(first)) groups.set(first, []);
    groups.get(first)!.push(p);
    for (const id of p.ids) represented.add(id);
  }
  return tracks.flatMap<Proposal | TrackView>((tr) => groups.get(tr.id) ?? (pending || represented.has(tr.id) ? [] : [tr]));
}

// i18n-ignore (literal metadata values written to the files)
const editions = ["Standard Edition", "Deluxe Edition", "Expanded Edition", "Anniversary Edition", "Limited Edition", "Special Edition", "Collector's Edition"] as const;

export function FieldReview(props: Props) {
  const t = useT();
  const publication = props.proposals.filter(p => p.alias || p.tag === "EDITION");
  if (props.scope !== "data" || !publication.length) return <ReviewTable {...props} />;
  return <>
    <ReviewTable {...props} proposals={props.proposals.filter(p => !publication.includes(p))} />
    <details open={publication.some(p => p.alias || p.value || p.required || props.choices[p.key]) || undefined}>
      <summary className="cursor-pointer font-medium">{t("norm.publication")}</summary>
      <ReviewTable {...props} proposals={publication} publication />
    </details>
  </>;
}

function ReviewTable({ editionLabels, tracks, scope, proposals, choices, setChoices, precision, publication }: Props & { publication?: boolean }) {
  const t = useT();
  const [pending, setPending] = useState(false);
  const [editing, setEditing] = useState<string>();

  const album = scope !== "track";
  const fields = scope === "data"
    ? proposals.filter((p) => !["ARTIST", "ALBUMARTIST", "ALBUM", "TITLE", "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"].includes(p.tag))
    : proposals.filter((p) => p.scope === scope);
  const variants = new Map(fields.filter(p => p.intl).map(p => [p.intl!.tag + ":" + p.ids.join(","), p]));
  const pairs = new Map(fields.filter(p => !p.intl).map(p => [p.key, variants.get(p.tag + ":" + p.ids.join(","))]));
  const paired = new Set(pairs.values());
  const pendingField = (p: Proposal) => {
    const pick = selection(p, choices);
    return !pick.checked && ((p.barcodeStatus && p.barcodeStatus !== "verified") || p.conflict || (p.ids.length > 0 && p.current !== pick.value) ||
      (!p.current && !p.intl));
  };
  const rows = fields.filter((p) => {
    if (paired.has(p)) return false;
    const variant = pairs.get(p.key);
    return !pending || editing === p.key || pendingField(p) || (variant && pendingField(variant));
  });
  const optional = optionalOffers(fields, choices);
  const eligible = fields.filter(p => !p.alias && selectable(p, selection(p, choices)));
  // If both suggestions are identical, bulk selection keeps the original and uses the translation.
  function change(next: Choices) {
    for (const p of fields) {
      const variant = pairs.get(p.key);
      if (!variant) continue;
      const base = selection(p, next);
      const alt = selection(variant, next);
      if (!base.checked || !alt.checked || base.value.trim() !== alt.value.trim()) continue;
      if (base.manual || (next[p.key] !== choices[p.key] && next[variant.key] === choices[variant.key])) {
        next[variant.key] = { ...alt, checked: false };
      } else next[p.key] = { ...base, checked: false };
    }
    setChoices(next);
  }
  const set = (p: Proposal, next: PickValue) => change({ ...choices, [p.key]: next });
  const check = (offers: Proposal[], checked = true) => change({
    ...choices,
    ...Object.fromEntries(offers.map(p => [p.key, { ...selection(p, choices), checked }])),
  });
  const positions = new Map(tracks.map((track) => [track.id, numberOf(track)]));
  const classes = ["style", "missing", "review", "warning", "international"] as const;
  const displayed = album ? rows : trackRows(tracks, rows, pending);
  return (
    <>
      {!publication && <><div className="flex flex-wrap items-center gap-3">
        <h3 className="mr-auto">{album ? t("norm.shared") : t("norm.tracks")}</h3>
        <label>
          <input type="checkbox" checked={pending} onChange={(e) => setPending(e.target.checked)} /> {t("norm.pending")}
        </label>
        {!!eligible.length && <>
          <Button size="sm" data-testid="norm-select-all" disabled={eligible.every(p => selection(p, choices).checked)}
            onClick={() => check(eligible)}>{t("norm.selectAll")}</Button>
          <Button size="sm" data-testid="norm-deselect-all" disabled={!eligible.some(p => selection(p, choices).checked)}
            onClick={() => check(eligible, false)}>{t("norm.deselectAll")}</Button>
        </>}
        {!!optional.length && (
          <Button size="sm" onClick={() => check(optional)}>
            {t("norm.optional", { n: optional.length })}
          </Button>
        )}
      </div>
      <p>{t("norm.defaults")}</p>
      <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
        {classes.map(kind => {
          const group = eligible.filter(p => !selection(p, choices).manual &&
            (kind === "international" ? !!p.intl : p.online?.name_class === kind));
          if (!group.length) return null;
          const count = group.filter(p => selection(p, choices).checked).length;
          return <label key={kind} className="inline-flex items-center gap-2">
            <input type="checkbox" data-testid={"norm-group-" + kind}
              ref={node => { if (node) node.indeterminate = count > 0 && count < group.length; }}
              checked={count === group.length} onChange={e => check(group, e.target.checked)} />
            {t(`norm.group.${kind}`)} ({count}/{group.length})
          </label>;
        })}
      </div>
      </>}
      {!rows.length && (pending || album) && <p role="status">{t("norm.empty")}</p>}
      {(!!rows.length || (!album && !pending)) && (
        <div className="norm-table">
          <table>
            <thead className={rows.every(p => p.tag === "TITLE" || p.tag === "ALBUM") ? "sr-only" : undefined}>
              <tr>
                <th>{t("norm.use")}</th>
                <th>{album ? t("norm.field") : "# / " + t("norm.field")}</th>
                <th>{t("norm.current")}</th>
                <th>{t("norm.proposal")}</th>
                <th>{t("norm.source")}</th>
              </tr>
            </thead>
            <tbody>
              {displayed.map((p) => {
                if ("id" in p)
                  return (
                    <tr key={p.id}>
                      <td>—</td>
                      <td>{numberOf(p)}</td>
                      <td>{lookup(p.tags, "TITLE")?.join(" / ") || p.filename}</td>
                      <td>{lookup(p.tags, "TITLE_INTL")?.join(" / ") || "—"}</td>
                      <td>{lookup(p.tags, "ARTIST")?.join(" / ")}</td>
                    </tr>
                  );
                const pick = selection(p, choices);
                const info =
                  pick.candidate === undefined
                    ? p.intl?.candidates.find((c) => c.value === pick.value)
                    : p.intl?.candidates[pick.candidate];
                const present = p.present ?? p.online?.current;
                const pos = p.ids.map((id) => positions.get(id)).join(", ");
                if (p.ids.length && (p.tag === "TITLE" || p.tag === "ALBUM")) {
                  return <tr key={p.key} onFocus={() => setEditing(p.key)}
                    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setEditing(undefined); }}>
                    <td colSpan={5} style={{ maxWidth: "none" }}>
                      <NameReview primary={p} variant={pairs.get(p.key)} choices={choices} change={change}
                        position={album && p.ids.length === tracks.length ? t("count.track", { n: tracks.length }) : pos} />
                    </td>
                  </tr>;
                }
                const label = p.tag + " " + pos;
                const editable = p.ids.length > 0;
                const update = (v: string, manual: boolean, candidate?: number) =>
                  set(p, {
                    value: v,
                    manual,
                    candidate,
                    sourceId: sourceOf(p),
                    checked: !!v.trim() && p.current !== v.trim(),
                  });
                return (
                  <tr
                    key={p.key}
                    className={unreviewedField(p, choices) ? "norm-attention" : undefined}
                    onFocus={() => setEditing(p.key)}
                    onBlur={(e) => {
                      if (!e.currentTarget.contains(e.relatedTarget)) setEditing(undefined);
                    }}
                  >
                    <td>
                      {!editable ? (
                        p.conflict || (p.barcodeStatus && p.barcodeStatus !== "verified") ? (
                          "—"
                        ) : (
                          <span className="norm-ok" aria-label={t("norm.matches")}>
                            ✓
                          </span>
                        )
                      ) : (
                        <input
                          type="checkbox"
                          aria-label={t("norm.use") + " " + label}
                          checked={pick.checked}
                          disabled={!selectable(p, pick)}
                          onChange={(e) => set(p, { ...pick, checked: e.target.checked })}
                        />
                      )}
                    </td>
                    <td>
                      {!album && <small>{pos}</small>}
                      <strong>{p.tag}</strong>
                      {p.online?.name_class && <small className={p.online.name_class === "warning" ? "text-amber-800 dark:text-amber-300" : ""}>
                        {p.online.name_class === "warning"
                          ? t(p.online.alignment === "duration_conflict" ? "norm.durationWarning" : "norm.versionWarning")
                          : t(`norm.group.${p.online.name_class}`)}
                      </small>}
                      {p.disc && <small>{t("norm.forDisc", { disc: p.disc, n: p.ids.length })}</small>}
                      {p.required && <small className="norm-required">{t("norm.required")}</small>}
                      {p.barcodeStatus ? (
                        <small className={p.barcodeStatus === "verified" ? "norm-ok" : "text-amber-800 dark:text-amber-300"}>
                          {t(`norm.barcode.${p.barcodeStatus}`)}
                        </small>
                      ) : (p.conflict || (p.current && editable && p.current !== pick.value)) && (
                        <small className="text-amber-800 dark:text-amber-300">{t("metadata.conflicts")}</small>
                      )}
                      {!editable && !p.conflict && !p.alias && <small className="norm-ok">{t("norm.matches")}</small>}
                      {album && editable && p.ids.length !== tracks.length && (
                        <details>
                          <summary>{t("count.track", { n: p.ids.length })}</summary>
                          {pos}
                        </details>
                      )}
                    </td>
                    <td>
                      {p.original ?? (p.current || "—")}
                      {p.original && p.current && <small>{p.current}</small>}
                    </td>
                    <td>
                      {!editable && p.alias ? (
                        p.barcodeStatus ? t(`norm.barcodeHelp.${p.barcodeStatus}`) : t(p.conflict ? "metadata.conflicts" : "norm.checkPublication")
                      ) : !editable ? (
                        p.current
                      ) : (
                        <>
                          <input
                            aria-label={label}
                            readOnly={!!p.alias && !p.editableAlias}
                            list={p.tag === "EDITION" && (!p.alias || p.editableAlias) ? "edition-values" : undefined}
                            className="input w-full min-w-40"
                            value={pick.value}
                            onChange={(e) => update(e.target.value, true)}
                            onBlur={() => {
                              if (!pick.manual || p.tag !== "DATE" || precision !== "year") return;
                              const year = plainDate(pick.value, precision);
                              if (year && year !== pick.value)
                                set(p, { ...pick, value: year, checked: pick.checked && year !== p.current });
                            }}
                          />
                          {p.tag === "EDITION" && (!p.alias || p.editableAlias) && <>
                            <datalist id="edition-values">
                              {[...new Set([...editions, ...editionLabels ?? []])].map(name =>
                                <option key={name} value={name} />)}
                            </datalist>
                            {!pick.value && <button className="link" type="button" onClick={() => update(editions[0], true)}>
                              {t("norm.setStandard")}
                            </button>}
                          </>}
                          {!!p.intl?.candidates.length && (
                            <details>
                              <summary>
                                {t("norm.options")} ({p.intl.candidates.length})
                              </summary>
                              {p.intl.candidates.map((c, i) => (
                                <div className="mt-2" key={i}>
                                  <button className="link" onClick={() => update(c.value, false, i)}>
                                    {c.value}
                                  </button>{" "}
                                  <SourceChip c={c} />
                                  {c.note && <small className="block text-amber-700 dark:text-amber-400">{tMsg(c.note)}</small>}
                                </div>
                              ))}
                            </details>
                          )}
                          {pick.manual && (
                            <button
                              className="link text-xs"
                              onClick={() => {
                                const next = { ...choices };
                                delete next[p.key];
                                setChoices(next);
                              }}
                            >
                              {t("norm.restore")}
                            </button>
                          )}
                        </>
                      )}
                    </td>
                    <td>
                      {!editable ? (
                        "—"
                      ) : pick.manual ? (
                        t("norm.manual")
                      ) : p.alias ? (
                        p.alias
                      ) : p.fromTitle ? (
                        t("norm.fromTitle")
                      ) : p.consensus ? (
                        t("norm.consensus")
                      ) : info ? (
                        <>
                          <SourceChip c={info} />
                          {info.note && <small className="block text-amber-700 dark:text-amber-400">{tMsg(info.note)}</small>}
                        </>
                      ) : p.online ? (
                        <>
                          {SOURCE_NAME[p.online.source]}
                          <small>{p.online.release}</small>
                          <MatchReasons reasons={p.online.reasons} />
                        </>
                      ) : (
                        "—"
                      )}
                      {present?.length && !p.replace ? (
                        <small>
                          {t("norm.present")} · {present.join(" / ")}
                        </small>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
