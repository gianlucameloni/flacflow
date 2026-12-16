import { useState } from "react";
import type { AlbumTracks, OnlineFill } from "../../api/types";
import { albumTitle } from "../../lib";
import { useT } from "../../i18n";
import { EditionMatch,type EditionComparison } from "../EditionMatch";
import { releaseFacts, MatchReasons, SOURCE_NAME } from "../intlShared";
import { Button } from "../ui/Button";

interface Props{
  album:AlbumTracks;
  result?:OnlineFill;
  busy:boolean;
  selected:string;
  select:(ref:string)=>void;
  search:(term:string)=>void;
}
export function Identify({album,result,busy,selected,select,search}:Props){
  const t=useT();
  const [comparison,setComparison]=useState<EditionComparison>();
  const [query,setQuery]=useState({artist:"",album:"",tracks:"",id:""});
  const [invalid,setInvalid]=useState(false);
  const options=result?.release_candidates??[];
  const matched=options.find(r=>r.id===selected);
  const a=album.album;
  const count=result?.observed_tracks??a.track_count;
  if(comparison&&options.length)return <EditionMatch albumId={a.id} comparison={comparison} candidates={options} matched={matched}
    confirmed={!!matched&&matched.id===result?.chosen&&result?.confirmed===true} workspace={album} workspaceError={undefined}
    onChoose={id=>{select(id);setComparison(undefined)}} onClose={()=>setComparison(undefined)}/>;
  return <>
    <div className="norm-card">
      <small>{t("norm.purchase")} · {a.provider_name}</small>
      <strong>{albumTitle(a)}</strong> · {a.artist} · {a.year} · {t("count.track",{n:count})} · {t.msg(a.source_summary)}
      {result?.barcode&&<small>{t("intlReview.barcode",{code:result.barcode})}</small>}
      {result?.declared_tracks&&result.declared_tracks!==count?<p className="text-amber-600">{t("norm.partial",{count,total:result.declared_tracks})}</p>:null}
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="primary" data-testid="norm-lookup" disabled={busy} onClick={()=>search("")}>{t("metadata.lookup")}</Button>
      <Button aria-pressed={selected==="none"} onClick={()=>select("none")}>{selected==="none"?"✓ ":""}{t("norm.local")}</Button>
      {!!options.length&&<Button onClick={()=>setComparison("workspace")}>{t("norm.compare")}</Button>}
      {options.length>1&&<Button onClick={()=>setComparison("online")}>{t("norm.compareTwo")}</Button>}
    </div>
    <details><summary>{t("metadata.extended")}</summary><form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={e=>{
      e.preventDefault();
      const fields={...query,id:query.id.trim()};
      if(/^https?:/i.test(fields.id)){
        try{const u=new URL(fields.id);if(u.username||u.password||u.protocol!=="https:")throw new Error();fields.id=u.origin+u.pathname}
        catch{setInvalid(true);return}
      }
      setInvalid(false);
      search(Object.entries(fields).filter(([,v])=>v.trim()).map(([k,v])=>k+":"+v.trim().replaceAll("|"," ")).join("|"));
    }}>
      {(["artist","album","tracks","id"] as const).map((k,i)=><label className="min-w-32 flex-1" key={k}>
        {t((["metadata.artist","metadata.titleQuery","metadata.trackCount","metadata.identifier"] as const)[i]!)}
        <input className="input w-full" type={k==="tracks"?"number":"text"} value={query[k]} onChange={e=>setQuery({...query,[k]:e.target.value})}/></label>)}
      <Button type="submit" disabled={busy}>{t("metadata.lookup")}</Button>{invalid&&<p role="alert">{t("be.edition.invalid_release")}</p>}
    </form></details>
    {result&&!options.length&&!busy&&<p role="status">{t("norm.noMatch")}</p>}
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {options.map(r=><div key={r.id} className="norm-card space-y-2" data-active={r.id===selected}>
        <button className="block w-full text-left" aria-pressed={r.id===selected} onClick={()=>select(r.id)} data-testid="norm-candidate">
          <small>{r.id===selected?"◉ ":"○ "}{SOURCE_NAME[r.source]} · {r.date||"—"}</small>
          <strong>{r.title}</strong><small>{r.artist}</small>
          {r.tracks!=null&&<span className={count===r.tracks?"norm-ok":"text-amber-600"}>{t("count.track",{n:r.tracks})}</span>}
          <small>{releaseFacts(r).join(" · ")}</small>
          {r.aligned_tracks!=null&&<small>{t("norm.aligned",{n:r.aligned_tracks,total:count})}</small>}
          {r.date_checked&&!r.date_matches&&<small className="text-amber-600">{t("norm.dateConflict")}</small>}
          <small>{r.confidence==="full"?t("norm.compatible"):t("norm.check")}</small>
        </button>
        <MatchReasons reasons={r.reasons}/>
      </div>)}
    </div>
  </>;
}
