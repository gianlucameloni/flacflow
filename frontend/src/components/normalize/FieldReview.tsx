import { useState } from "react";
import type { TrackView } from "../../api/types";
import { useT } from "../../i18n";
import { lookup } from "../../grid/tags";
import { MatchReasons, SourceChip, SOURCE_NAME } from "../intlShared";
import { Button } from "../ui/Button";
import { numberOf } from "./MatrixReview";
import { selection, sourceOf, type Choices, type PickValue, type Proposal } from "./decisions";

interface Props {
  tracks: TrackView[];
  scope: Proposal["scope"];
  proposals: Proposal[];
  choices: Choices;
  setChoices:(choices:Choices)=>void;
  precision:string;
}
export function FieldReview({tracks,scope,proposals,choices,setChoices,precision}:Props){
  const t=useT();
  const [pending,setPending]=useState(false);
  const album=scope==="album";
  const set=(p:Proposal,next:PickValue)=>setChoices({...choices,[p.key]:next});
  const fields=proposals.filter(p=>p.scope===scope);
  const rows=fields.filter(p=>!pending||(!selection(p,choices).checked&&p.ids.length));
  const optional=fields.filter(p=>!p.required&&!p.intl&&!p.replace&&p.value&&!choices[p.key]&&!p.online?.current.length);
  const positions=new Map(tracks.map(track=>[track.id,numberOf(track)]));
  const represented=new Set(rows.flatMap(r=>r.ids));
  return <>
    <div className="flex flex-wrap items-center gap-3">
      <h3 className="mr-auto">{album?t("norm.shared"):t("norm.tracks")}</h3>
      <label><input type="checkbox" checked={pending} onChange={e=>setPending(e.target.checked)}/> {t("norm.pending")}</label>
      {!!optional.length&&<Button size="sm" onClick={()=>setChoices({...choices,...Object.fromEntries(optional.map(p=>[p.key,{...selection(p,choices),checked:true}]))})}>{t("norm.optional",{n:optional.length})}</Button>}
    </div>
    <p>{t("norm.defaults")}</p>
    {!rows.length&&(pending||album)&&<p role="status">{t("norm.empty")}</p>}
    {(!!rows.length||(!album&&!pending))&&<div className="norm-table"><table>
      <thead><tr><th>{t("norm.use")}</th><th>{album?t("norm.field"):"# / "+t("norm.field")}</th><th>{t("norm.current")}</th><th>{t("norm.proposal")}</th><th>{t("norm.source")}</th></tr></thead>
      <tbody>{rows.map(p=>{
        const pick=selection(p,choices);
        const info=p.intl?.candidates.find(c=>c.value===pick.value);
        const pos=p.ids.map(id=>positions.get(id)).join(", ");
        const label=p.tag+" "+pos;
        const editable=p.ids.length>0;
        const update=(v:string,manual:boolean)=>set(p,{value:v,manual,sourceId:sourceOf(p),checked:!!v.trim()&&p.current!==v.trim()});
        return <tr key={p.key}>
          <td>{!editable?<span className="norm-ok" aria-label={t("norm.matches")}>✓</span>:
            <input type="checkbox" aria-label={t("norm.use")+" "+label} checked={pick.checked} disabled={!pick.value.trim()||pick.value.trim()===p.current}
              onChange={e=>set(p,{...pick,checked:e.target.checked})}/>}</td>
          <td>{!album&&<small>{pos}</small>}<strong>{p.tag}</strong>
            {p.required&&<small className="norm-required">{t("norm.required")}</small>}
            {p.current&&editable&&p.current!==pick.value&&<small className="text-amber-600">{t("metadata.conflicts")}</small>}
            {!editable&&<small className="norm-ok">{t("norm.matches")}</small>}
            {album&&editable&&p.ids.length!==tracks.length&&<details><summary>{t("count.track",{n:p.ids.length})}</summary>{pos}</details>}</td>
          <td>{p.original??(p.current||"—")}{p.original&&p.current&&<small>{p.current}</small>}</td>
          <td>{!editable?p.current:<>
            <input aria-label={label} className="input w-full min-w-40" value={pick.value} onChange={e=>update(e.target.value,true)}
              onBlur={()=>{if(p.tag==="DATE"&&precision==="year"&&/^\d{4}-\d{2}(-\d{2})?$/.test(pick.value))update(pick.value.slice(0,4),true)}}/>
            {!!p.intl?.candidates.length&&<details><summary>{t("norm.options")} ({p.intl.candidates.length})</summary>
              {p.intl.candidates.map((c,i)=><div className="mt-2" key={i}><button className="link" onClick={()=>update(c.value,false)}>{c.value}</button> <SourceChip c={c}/></div>)}</details>}
            {pick.manual&&<button className="link text-xs" onClick={()=>{const next={...choices};delete next[p.key];setChoices(next)}}>{t("norm.restore")}</button>}
          </>}</td>
          <td>{!editable?"—":pick.manual?t("norm.manual"):p.consensus?t("norm.consensus"):info?<SourceChip c={info}/>:p.online?<>{SOURCE_NAME[p.online.source]}<small>{p.online.release}</small><MatchReasons reasons={p.online.reasons}/></>:"—"}
          {p.online?.current.length&&!p.replace?<small>{t("norm.present")} · {p.online.current.join(" / ")}</small>:null}</td>
        </tr>;
      })}
      {!album&&!pending&&tracks.filter(tr=>!represented.has(tr.id)).map(tr=><tr key={tr.id}>
        <td>—</td><td>{numberOf(tr)}</td><td>{lookup(tr.tags,"TITLE")?.join(" / ")||tr.filename}</td>
        <td>{lookup(tr.tags,"TITLE_INTL")?.join(" / ")||"—"}</td><td>{lookup(tr.tags,"ARTIST")?.join(" / ")}</td></tr>)}</tbody>
    </table></div>}
  </>;
}
