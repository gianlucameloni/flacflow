import { useState } from "react";
import { tMsg, useT } from "../../i18n";
import { MatchReasons, SourceChip, SOURCE_NAME } from "../intlShared";
import { selectable, selection, type Choices, type Proposal } from "./decisions";

export function NameReview({ primary, variant, position, choices, change }: {
  primary: Proposal;
  variant?: Proposal;
  position: string;
  choices: Choices;
  change: (next: Choices) => void;
}) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const base = selection(primary, choices);
  const alt = variant && selection(variant, choices);
  const show = expanded || alt?.value || variant?.current || variant?.intl?.candidates.length;
  const online = primary.online;
  function edit(p: Proposal, value: string, manual: boolean, candidate?: number) {
    const next = { ...choices, [p.key]: { ...selection(p, {}), checked: !!value.trim() && value.trim() !== p.current,
      value, manual, candidate } };
    change(next);
  }
  function field(p: Proposal) {
    const pick = selection(p, choices);
    const inactive = p.online && !pick.checked && !pick.manual;
    const label = p.tag + " " + position;
    const candidate = pick.candidate === undefined ? p.intl?.candidates.find(c => c.value === pick.value)
      : p.intl?.candidates[pick.candidate];
    return <div className="grid items-center gap-2 sm:grid-cols-[minmax(8rem,1fr)_minmax(12rem,2fr)_minmax(7rem,1fr)]">
      <div>
        <span className="block text-xs font-semibold">{t(p.intl ? "norm.intlName" : "norm.workspaceName")}</span>
        <span>{p.current || "—"}</span>
      </div>
      <div>
        <div className="flex items-center gap-2">
          {selectable(p, pick) && <input type="checkbox" aria-label={t("norm.use")+" "+label} checked={pick.checked}
            onChange={e => change({ ...choices, [p.key]: { ...pick, checked: e.target.checked } })} />}
          <input className="input w-full min-w-0" aria-label={label} value={inactive ? "" : pick.value}
            placeholder={inactive && p.current ? t("norm.keeping", { title: p.current }) : undefined}
            onChange={e => edit(p, e.target.value, true)} />
        </div>
        <div className="flex flex-wrap gap-x-3 text-xs">
          {pick.checked && <button className="link" onClick={() => change({ ...choices, [p.key]: { ...pick, checked: false } })}>{t("norm.keepCurrent")}</button>}
          {pick.manual && <button className="link" onClick={() => {
            const next = { ...choices };
            delete next[p.key];
            change(next);
          }}>{t("norm.restore")}</button>}
          {p.intl?.candidates.map((c, i) => c !== candidate && <button key={i} className="link" onClick={() => edit(p, c.value, false, i)}>
            {c.value} · <SourceChip c={c} />
          </button>)}
        </div>
      </div>
      <div className="text-xs">
        {pick.checked && p.current && p.intl && <p className="text-amber-800 dark:text-amber-300">{t("metadata.conflicts")}</p>}
        {pick.manual ? t("norm.manual") : candidate ? <SourceChip c={candidate} /> : p.online &&
          <>{SOURCE_NAME[p.online.source]} <MatchReasons reasons={p.online.reasons} /></>}
        {candidate?.note && <small className="text-amber-700 dark:text-amber-400">{tMsg(candidate.note)}</small>}
      </div>
    </div>;
  }
  return <div className="space-y-3" data-testid="name-review">
    <div className="flex flex-wrap items-center gap-3">
      <strong>{primary.tag} · {position}</strong>
      {online?.name_class && <span className="text-xs">{online.name_class === "warning"
        ? t(online.alignment === "duration_conflict" ? "norm.durationWarning" : "norm.versionWarning")
        : t(`norm.group.${online.name_class}`)}</span>}
      {online && <span className="text-xs">{SOURCE_NAME[online.source]} · {primary.value}</span>}
      {online && <button className="link text-xs" onClick={() => {
        const next = { ...choices, [primary.key]: { ...selection(primary, {}), checked: true } };
        if (variant && alt && alt.value === primary.value) next[variant.key] = { ...alt, checked: false };
        change(next);
      }}>{t("norm.asPrimary")}</button>}
      {online && variant && alt && <button className="link text-xs" onClick={() => {
        const candidate = variant.intl?.candidates.findIndex(c => c.value === primary.value) ?? -1;
        change({ ...choices, [primary.key]: { ...base, checked: false },
          [variant.key]: { ...alt, value: primary.value, manual: candidate < 0, candidate: candidate < 0 ? undefined : candidate,
            checked: primary.value !== variant.current } });
      }}>{t("norm.asIntl")}</button>}
    </div>
    {field(primary)}
    {variant && (show ? field(variant) :
      <button className="link text-xs" onClick={() => setExpanded(true)}>+ {t("norm.addIntl")}</button>)}
  </div>;
}
