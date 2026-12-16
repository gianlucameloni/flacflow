import type { AlbumContext, Decision } from "../../api/normalization";
import type { IntlField, IntlTitles, OnlineFill, OnlineFillField, TrackView } from "../../api/types";
import { hasCjk } from "../../grid/intl";
import { lookup } from "../../grid/tags";
import { recommendation, toEdit } from "../intlShared";

export interface PickValue {
  value: string;
  checked: boolean;
  manual?: boolean;
  sourceId?: string;
}
export interface Proposal {
  key: string;
  tag: string;
  ids: number[];
  current: string;
  value: string;
  required: boolean;
  selected: boolean;
  scope: "album" | "track";
  online?: OnlineFillField;
  replace?: boolean;
  intl?: IntlField;
  consensus?: boolean;
  original?: string;
}
export type Choices = Record<string, PickValue>;
const idOf = (tag: string, ids: number[], replace = false) => [tag, replace ? "replace" : "fill", ...ids].join(":");

export function selection(p: Proposal, choices: Choices): PickValue {
  const prior = choices[p.key];
  if (prior && (prior.manual || prior.sourceId === sourceOf(p))) return prior;
  return { checked: !prior && p.selected, value: p.value, sourceId: sourceOf(p) };
}
export function sourceOf(p: Proposal) {
  return JSON.stringify([p.online?.release, p.value, p.intl?.candidates.map(c=>[c.release,c.value,c.source,c.kind])]);
}

export function propose(ctx: AlbumContext, tracks: TrackView[], remote?: OnlineFill, intl?: IntlTitles) {
  const rows: Proposal[] = [];
  const {required, recommended, album} = ctx.schema;
  const keys = new Set([...required,...recommended]);
  const values = (id: number, k: string) => lookup(ctx.tags[id] ?? {}, k) ?? [];
  const all = tracks.map(t=>t.id);
  const added = new Set<string>();
  const add = (p: Proposal) => {if(!added.has(p.key)){rows.push(p);added.add(p.key)}};
  const shared = new Set([...album,"ALBUM","DATE","ALBUMARTIST","LABEL","CATALOGNUMBER","BARCODE","PUBLISHER","DISCTOTAL"]);
  for (const tag of keys) {
    if (!shared.has(tag) || tag.endsWith("_INTL")) continue;
    const present = [...new Set(all.flatMap(id=>values(id,tag)).map(v=>v.trim()).filter(Boolean))];
    const missing = all.filter(id=>!values(id,tag).some(v=>v.trim()));
    const common = present.length===1 ? present[0]! : "";
    const consensus = common && ["DATE","ALBUM","LABEL","BARCODE","DISCTOTAL","ALBUMARTIST"].includes(tag)
      && !all.some(id=>values(id,tag).length>1) && !(tag==="DATE" && ctx.precision==="year" && common.length!==4);
    if (missing.length && consensus && !remote?.fields.some(f=>f.tag===tag&&f.value!==common)) {
      add({key:idOf(tag,missing),tag,ids:missing,current:"",value:common,required:required.includes(tag),selected:required.includes(tag),scope:"album",consensus:true});
    }
  }
  for(const f of [...(remote?.fields??[]),...(remote?.differs??[])]) {
    const replace="severity" in f;
    if(!keys.has(f.tag))continue;
    const ids=all.filter(id=>f.track_ids.includes(id));
    if(!ids.length)continue;
    const conflict = f.current.some(v=>v.trim()!==f.value);
    add({key:idOf(f.tag,ids,replace),tag:f.tag,ids,current:replace?f.current.join(" / "):"",value:f.value,required:required.includes(f.tag),
      selected:!replace&&!conflict&&required.includes(f.tag)&&f.ticked&&!!remote?.confirmed,scope:"album",online:f,replace});
  }
  for(const tag of keys){
    if (!shared.has(tag)||tag.endsWith("_INTL"))continue;
    const ids=all.filter(id=>!values(id,tag).some(v=>v.trim()));
    const present=[...new Set(all.flatMap(id=>values(id,tag)))];
    if(!ids.length&&rows.some(r=>r.tag===tag))continue;
    if(!ids.length&&!required.includes(tag))continue;
    const key=idOf(tag,ids);
    add({key,tag,ids,current:ids.length?"":present.join(" / "),value:ids.length?"":present.join(" / "),required:required.includes(tag),selected:false,scope:"album"});
  }
  // Fill missing per-track fields individually. Never infer disc totals from a partial purchase.
  for(const id of all){
    for(const tag of keys){
      if(shared.has(tag)||tag.endsWith("_INTL")||values(id,tag).some(v=>v.trim())||!required.includes(tag))continue;
      if(rows.some(r=>r.tag===tag&&r.ids.includes(id)))continue;
      add({key:idOf(tag,[id]),tag,ids:[id],current:"",value:"",required:true,selected:false,scope:"track"});
    }
  }
  const offer = (f: IntlField) => {
    if(f.ambiguous||!["TITLE","ALBUM"].includes(f.tag)||!keys.has(f.tag))return;
    if(!hasCjk(f.current)&&!f.existing&&!f.candidates.some(c=>!c.style_only))return;
    const rec=recommendation(f);
    const value=rec?.value??f.existing??f.candidates[0]?.value??"";
    add({key:idOf(f.intl_tag,f.track_ids),tag:f.intl_tag,ids:f.track_ids,current:f.existing??"",original:f.current,value,
      required:required.includes(f.intl_tag),selected:!f.existing&&!!rec&&rec.kind==="official"&&!!intl?.chosen&&rec.value.trim()!==f.current.trim(),
      scope:f.tag==="ALBUM"?"album":"track",intl:f});
  };
  intl?.fields.forEach(offer);
  // Preserve the ability to type a missing translation without a network connection.
  for(const tag of ["TITLE","ALBUM"] as const){
    const groups=new Map<string,number[]>();
    for(const id of all){
      const original=values(id,tag)[0];
      if(!original||!hasCjk(original)||values(id,tag+"_INTL").some(Boolean)||intl?.fields.some(f=>f.tag===tag&&f.track_ids.includes(id)))continue;
      const key=tag==="TITLE"?String(id):original;
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key)!.push(id);
    }
    for(const group of groups.values())offer({tag,intl_tag:tag+"_INTL",current:values(group[0]!,tag)[0]!,existing:null,candidates:[],recommended:null,track_ids:group});
  }
  return rows;
}

export function compile(rows: Proposal[], choices: Choices){
  const out: Pick<Decision,"edits"|"intl_edits"|"local_edits">={edits:[],intl_edits:[],local_edits:[]};
  for(const p of rows){
    const choice=selection(p,choices),value=choice.value.trim();
    if(!choice.checked||!value||value===p.current||!p.ids.length)continue;
    if(p.intl){
      const edit=choice.manual?{tag:p.intl.tag,track_ids:p.ids,value}:toEdit(p.intl,value);
      out.intl_edits.push(edit);
    }else if(p.online&&!choice.manual){
      const {expected,source,release,proposal_id}=p.online;
      out.edits.push({tag:p.tag,track_ids:p.ids,value,expected,source,release,proposal_id,replace:p.replace});
    }else{
      out.local_edits.push({tag:p.tag,track_ids:p.ids,value,source:p.consensus&&!choice.manual?"consensus":"manual"});
    }
  }
  return out;
}
