import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

// Load the real shared TSX helpers without a browser, a network listener or dependency scanning.
const server = await createServer({
  configFile:false, server:{middlewareMode:true,watch:null,ws:false}, optimizeDeps:{noDiscovery:true},
});
const { propose, compile, selection, unreviewedField, optionalOffers, plainDate, withNameEditors } = await server.ssrLoadModule("/src/components/normalize/decisions.ts");
const { trackRows } = await server.ssrLoadModule("/src/components/normalize/FieldReview.tsx");
const { creditOverrides, pairSoloCredits } = await server.ssrLoadModule("/src/components/normalize/ArtistOffers.tsx");
const {
  applyNameMode,
  availableModes,
  isIntlContext,
  isPendingNameProposal,
  projectExportName,
  recommendedMode,
  styleDiffParts,
} = await server.ssrLoadModule("/src/components/normalize/nameMode.ts");
await server.close();

const schema = { required:["DATE"], recommended:["LABEL","GENRE"], album:["DATE","LABEL","GENRE"] };
const tracks = [{id:1},{id:2}];
const ctx = { schema, precision:"year", tags:{1:{DATE:["2003-03-11"]},2:{}} };
const release = "musicbrainz:edition";
const field = { tag:"LABEL", value:"Aurora", release, source:"musicbrainz", track_ids:[1,2], current:[], ticked:true, level:"edition" };
const online = (...fields)=>({chosen:release, confirmed:true, fields, differs:[]});

test("an unchecked DATE replacement needs attention until reviewed for this edition", () => {
  const date = { ...field, tag:"DATE", track_ids:[1], current:["2003-03-11"], value:"2004", severity:"warning" };
  const proposal = propose(ctx, tracks, {...online(), differs:[date]}).find(p => p.replace);
  assert.equal(unreviewedField(proposal, {}), true);
  assert.deepEqual(compile([proposal], {}).edits, []);
  const kept = { [proposal.key]: selection(proposal, {}) };
  assert.equal(unreviewedField(proposal, kept), false);
  assert.equal(unreviewedField({...proposal, value:"2005"}, kept), true);
  assert.equal(unreviewedField({...proposal, value:proposal.current}, {}), false);
  assert.equal(unreviewedField({...proposal, selected:true}, {}), false);
});

test("consensus requires one distinct, valid date before applying precision only to the gaps",()=>{
  assert.deepEqual(compile(propose(ctx,tracks),{}).local_edits,[{tag:"DATE",track_ids:[2],value:"2003",source:"consensus"}]);
  for(const date of ["2003-02-29","0000","DATE","2003-12-32"])assert.equal(plainDate(date,"year"),undefined);
  assert.equal(plainDate("2004-02-29","full"),"2004-02-29");
  assert.equal(plainDate("2003-04","full"),undefined);
  assert.equal(plainDate("2003-04","keep"),"2003-04");
  const mixed = {...ctx,tags:{...ctx.tags,3:{DATE:["2003-03-10"]}}};
  assert.deepEqual(compile(propose(mixed,[...tracks,{id:3}]),{}).local_edits,[]);
  assert.deepEqual(compile(propose({...ctx,removed:{2:["DATE"]}},tracks),{}).local_edits,[]);
});

test("a local match cannot bypass an unsafe online proposal or restore a removed value",()=>{
  const base={...ctx,tags:{1:{DATE:["2003"]},2:{}}};
  const date={...field,tag:"DATE",value:"2003",track_ids:[2],current:["2003"]};
  for(const remote of [online({...date,ticked:false}),online({...date,release:"other"}), {...online(date),confirmed:false}]){
    const changes=compile(propose(base,tracks,remote),{});
    assert.deepEqual(changes.edits,[]);
    assert.deepEqual(changes.local_edits,[]);
  }
  assert.equal(compile(propose(base,tracks,online(date)),{}).edits.length,1);
  assert.equal(compile(propose({...base,removed:{2:["DATE"]}},tracks,online(date)),{}).edits.length,0);
});

test("optional selection excludes hints, conflicts, low confidence, stale groups and explicit decisions",()=>{
  const remote=online(field,{...field,tag:"GENRE",level:"hint"});
  const rows=propose(ctx,tracks,remote);
  const optional=optionalOffers(rows,{});
  assert.deepEqual(optional.map(p=>p.tag),["LABEL"]);
  for(const patch of [{ticked:false},{current:["Other"]},{track_ids:[1,99]},{release:"other"}]){
    assert.deepEqual(optionalOffers(propose(ctx,tracks,online({...field,...patch})),{}),[]);
  }
  const label=optional[0];
  const manual={[label.key]:{value:"My label",checked:true,manual:true}};
  assert.deepEqual(optionalOffers(rows,manual),[]);
  const updated=propose(ctx,tracks,online({...field,value:"New Label"}));
  assert.equal(compile(updated,manual).local_edits.find(e=>e.tag==="LABEL").value,"My label");
  assert.deepEqual(optionalOffers(updated,{[label.key]:{...selection(label,{}),checked:false}}),[]);
});

test("international variants retain the evidence for the selected market even with equal text",()=>{
  const base={...ctx,schema:{...schema,required:["TITLE"]},tags:{1:{TITLE:["夜"]},2:{TITLE:["雨"]}}};
  const candidate={release,source:"itunes",kind:"official",value:"Night",confidence:"full"};
  const title={tag:"TITLE",intl_tag:"TITLE_INTL",track_ids:[1],current:"夜",existing:null,recommended:1,
    candidates:[{...candidate,market:"GB"},{...candidate,market:"US"}]};
  const rows=propose(base,tracks,undefined,{chosen:release,fields:[title]});
  assert.equal(compile(rows,{}).intl_edits[0].evidence.market,"US");
  const row=rows.find(p=>p.intl===title);
  assert.equal(compile(rows,{[row.key]:{...selection(row,{}),candidate:0}}).intl_edits[0].evidence.market,"GB");
  for(const extra of [{ambiguous:true},{existing:"Evening"},{candidates:[candidate,{...candidate,release:"other"}]}]){
    assert.deepEqual(compile(propose(base,tracks,undefined,{chosen:release,fields:[{...title,...extra}]}),{}).intl_edits,[]);
  }
});

test("track rows keep disc order, group fields per track and never split an online proof",()=>{
  const all=[{id:3},{id:2},{id:1},{id:4}];
  const base={...ctx,schema:{...schema,required:["TITLE","TRACKTOTAL"]},tags:{
    3:{TITLE:["Intro"],TRACKTOTAL:["4"]},2:{TITLE:["夜"],TRACKTOTAL:["2"]},1:{TRACKTOTAL:["2"]},4:{TITLE:["雨"],TRACKTOTAL:["4"]},
  }};
  const diff={...field,tag:"TRACKTOTAL",severity:"warn",current:["2"],value:"4",ticked:false};
  const rows=propose(base,all,{...online(),differs:[diff]}).filter(p=>p.scope==="track");
  assert.deepEqual(trackRows(all,rows,false).map(r=>r.id??r.key),[3,"TRACKTOTAL:replace:2:1","TITLE_INTL:fill:2","TITLE:fill:1","TITLE_INTL:fill:4"]);
  assert.deepEqual(compile(rows,{}).edits,[]);
});

test("restoring a saved automatic decision requires the same reliability on refresh",()=>{
  const base={...ctx,tags:{1:{},2:{}}};
  const date={...field,tag:"DATE",value:"2003"};
  const [row]=propose(base,tracks,online(date));
  const saved={[row.key]:selection(row,{})};
  assert.equal(saved[row.key].checked,true);
  const updated=propose(base,tracks,online({...date,ticked:false}));
  assert.deepEqual(compile(updated,saved).edits,[]);
});

test("missing track totals group by known disc and never assume the purchase is complete",()=>{
  const context={...ctx,schema:{required:["TRACKTOTAL"],album:[],recommended:[]},tags:{
    1:{DISCNUMBER:["1/2"]},2:{DISCNUMBER:["1"]},3:{DISCNUMBER:["2"]},4:{},5:{DISCNUMBER:["2"],TRACKTOTAL:["9"]},
  }};
  const rows=propose(context,[1,2,3,4,5].map(id=>({id})));
  assert.deepEqual(rows.map(p=>[p.disc,p.ids,p.value,p.selected]),[
    [1,[1,2],"",false],[2,[3],"",false],[undefined,[4],"",false],
  ]);
  assert.deepEqual(compile(rows,{[rows[0].key]:{value:"12",checked:true,manual:true}}).local_edits,
    [{tag:"TRACKTOTAL",track_ids:[1,2],value:"12",source:"manual"}]);
});

test("selected spellings target standard fields and retain the release and exact expected values",()=>{
  const base={...ctx,schema:{...schema,recommended:[],required:["TITLE"]},tags:{1:{TITLE:["pure circle"]}}};
  const candidate={release,source:"musicbrainz",kind:"official",value:"Pure Circle",confidence:"full",style_only:true};
  const title={tag:"TITLE",intl_tag:"TITLE_INTL",track_ids:[1],current:"pure circle",existing:null,recommended:null,candidates:[candidate]};
  const offer={...field,tag:"TITLE",value:candidate.value,track_ids:[1],current:["pure circle"],
    expected:{1:["pure circle"]},severity:"info",name_class:"style"};
  const review=(patch={},context=base)=>propose(context,[tracks[0]],{...online(),differs:[{...offer,...patch}]},
    {chosen:release,fields:[title]});
  const rows=review();
  assert.equal(rows.length,1);
  const [row]=rows;
  assert.equal(selection(row,{}).checked,true);
  assert.deepEqual(compile(rows,{}).intl_edits,[]);
  const [edit]=compile(rows,{}).edits;
  assert.equal(edit.value,"Pure Circle");
  assert.equal(edit.tag,"TITLE");
  assert.equal(edit.release,release);
  assert.deepEqual(edit.expected,offer.expected);
  assert.equal(edit.replace,true);
  assert.equal(compile(rows,{[row.key]:{...selection(row,{}),checked:false}}).edits.length,0);
  assert.deepEqual(review({release:"itunes:other"}),[]);
  assert.equal(review({}, {...base,removed:{1:["TITLE"]}})[0].selected,false);
});

test("Album preselects required gaps from the confirmed edition and remembers opting out", () => {
  const base = { ...ctx, tags: { 1: { YEAR: ["2003"] }, 2: {} },
    schema: { ...schema, required: ["DATE", "BARCODE", "TITLE"] } };
  const date = { ...field, tag: "DATE", value: "2003", ticked: false, reasons: ["year_only"] };
  const barcode = { ...field, tag: "BARCODE", value: "4006381333931", ticked: false };
  const remote = online(date, barcode, { ...field, ticked: false }, { ...field, tag: "TITLE", ticked: false });
  const rows = propose(base, tracks, remote);
  assert.deepEqual(compile(rows, {}).edits.map(e => e.tag), ["DATE", "BARCODE"]);
  const choice = { [rows[0].key]: { ...selection(rows[0], {}), checked: false } };
  assert.deepEqual(compile(rows, choice).edits.map(e => e.tag), ["BARCODE"]);
  for (const patch of [{ reasons: ["removed"] }, { level: "hint" }, { current: ["2002"] }, { release: "other" }]) {
    assert.deepEqual(compile(propose(base, tracks, online({ ...date, ...patch })), {}).edits, []);
  }
  assert.deepEqual(compile(propose(base, tracks, { ...remote, confirmed: false }), {}).edits, []);
});

test("regional spellings alone never create an international tag", () => {
  const chosen = "itunes:1273975257";
  const tags = { ALBUM:["LoopLullaby"], TITLE:["tree,stone"] };
  const base = { ...ctx, schema:{...schema,required:["ALBUM","TITLE"]}, tags:{1:tags} };
  const candidate = {release:chosen,source:"itunes",kind:"official",confidence:"full",style_only:true,edition_style:true};
  const edition = {chosen, release_candidates:[{id:chosen,store:"US"}],fields:[
    {tag:"ALBUM",intl_tag:"ALBUM_INTL",track_ids:[1],current:"LoopLullaby",existing:null,recommended:null,
      candidates:[{...candidate,value:"Loop Lullaby",market:"US"}]},
    {tag:"TITLE",intl_tag:"TITLE_INTL",track_ids:[1],current:"tree,stone",existing:null,recommended:null,
      candidates:[{...candidate,value:"tree, stone",market:"JP"},{...candidate,value:"Tree, Stone",market:"US"}]},
  ]};
  assert.deepEqual(compile(propose(base,[tracks[0]],undefined,edition),{}).intl_edits,[]);
  const stored = propose({...base,tags:{1:{...tags,TITLE_INTL:["My title"]}}},[tracks[0]],undefined,
    {...edition,fields:[{...edition.fields[1],existing:"My title"}]}).find(p=>p.intl);
  assert.equal(stored.value,"My title");
  assert.equal(stored.selected,false);
});

test("a single edition translation is preselected even when a different track reduced album confidence", () => {
  const base = {...ctx,schema:{...schema,required:["TITLE"]},tags:{1:{TITLE:["東京"]}}};
  const candidate = {release,source:"itunes",kind:"official",value:"Tokyo",confidence:"low"};
  const row = (...candidates) => propose(base,[tracks[0]],undefined,{chosen:release,fields:[
    {tag:"TITLE",intl_tag:"TITLE_INTL",track_ids:[1],current:"東京",existing:null,recommended:null,candidates}
  ]}).find(p=>p.intl);
  assert.equal(row(candidate).selected,true);
  assert.equal(row({...candidate,kind:"translation",source:"discogs"}).selected,true);
  assert.equal(row({...candidate,note:{code:"intl.note_duration"}}).selected,false);
  assert.equal(row(candidate,{...candidate,value:"Tokyo City"}).selected,false);
  assert.equal(row({...candidate,release:"other"}).selected,false);
});

test("warnings and substantive changes need explicit selection for each standard field",()=>{
  for(const tag of ["ALBUM","TITLE","ARTIST","ALBUMARTIST"]){
    const base={...ctx,schema:{...schema,recommended:[],required:[tag]},tags:{1:{[tag]:["Before"]}}};
    const offer={...field,tag,value:"After",current:["Before"],track_ids:[1],severity:"warn",ticked:false};
    for(const name_class of ["review","warning"]){
      const rows=propose(base,[tracks[0]],{...online(),differs:[{...offer,name_class}]});
      assert.equal(rows.length,1);
      const [row]=rows;
      assert.equal(selection(row,{}).checked,false);
      assert.equal(compile(rows,{[row.key]:{...selection(row,{}),checked:true}}).edits[0].tag,tag);
    }
  }
});

test("monolingual Latin albums stay out of internationalization mode unless opted in", () => {
  const base = {
    ...ctx,
    schema: { ...schema, required: ["ALBUM", "TITLE", "ARTIST"] },
    tags: { 1: { ALBUM: ["Tree,Stone"], TITLE: ["tree,stone"], ARTIST: ["Aria Nova"] } },
  };
  const offer = {
    ...field, tag: "TITLE", value: "Tree, Stone", current: ["tree,stone"],
    track_ids: [1], severity: "info", name_class: "style", ticked: true,
  };
  const rows = withNameEditors(base, [tracks[0]], propose(base, [tracks[0]], { ...online(), differs: [offer] }));
  assert.equal(isIntlContext(base, [tracks[0]], rows, {}, false), false);
  assert.equal(isIntlContext(base, [tracks[0]], rows, {}, true), true);
  assert.deepEqual(availableModes(rows, false), ["style", "adopt", "fill"]);
  assert.equal(recommendedMode(true, rows, false), "style");
  assert.deepEqual(
    styleDiffParts("tree,stone", "Tree, Stone"),
    [
      { text: "Tree, S", changed: true },
      { text: "tone", changed: false },
    ],
  );
});

test("reverse internationalization pairs Japanese edition with Latin purchase atomically", () => {
  const base = {
    ...ctx,
    schema: { ...schema, required: ["ALBUMARTIST", "ARTIST", "ALBUM", "TITLE"] },
    tags: {
      1: { ALBUMARTIST: ["Rokudenashi"], ARTIST: ["Rokudenashi"], ALBUM: ["Frozen Flower"], TITLE: ["End Roll"] },
      2: { ALBUMARTIST: ["Rokudenashi"], ARTIST: ["Rokudenashi"], ALBUM: ["Frozen Flower"], TITLE: ["Whisper"] },
    },
  };
  const remote = {
    ...online(),
    differs: [
      { ...field, severity: "info", tag: "ALBUMARTIST", track_ids: [1, 2], current: ["Rokudenashi"], value: "ロクデナシ", ticked: false, name_class: "review" },
      { ...field, severity: "info", tag: "ARTIST", track_ids: [1], current: ["Rokudenashi"], value: "ロクデナシ", ticked: false, name_class: "review" },
      { ...field, severity: "info", tag: "ARTIST", track_ids: [2], current: ["Rokudenashi"], value: "ロクデナシ", ticked: false, name_class: "review" },
      { ...field, severity: "info", tag: "ALBUM", track_ids: [1, 2], current: ["Frozen Flower"], value: "六花", ticked: false, name_class: "review" },
      { ...field, severity: "info", tag: "TITLE", track_ids: [1], current: ["End Roll"], value: "エンドロール", ticked: false, name_class: "review" },
      { ...field, severity: "warn", tag: "TITLE", track_ids: [2], current: ["Whisper"], value: "囁き (Bonus)", ticked: false, name_class: "warning", alignment: "duration_conflict" },
    ],
  };
  const rows = withNameEditors(base, tracks, propose(base, tracks, remote));
  assert.equal(isIntlContext(base, tracks, rows, {}, false), true);
  assert.equal(recommendedMode(true, rows, false), "pair");

  const choices = applyNameMode("pair", {}, false, rows, {});
  const compiled = compile(rows, choices);
  // Track 1, Album, Artists paired atomically; Track 2 warning stays held!
  assert.deepEqual(
    compiled.edits.map((e) => [e.tag, e.track_ids, e.value]).sort(),
    [
      ["ALBUM", [1, 2], "六花"],
      ["ALBUMARTIST", [1, 2], "ロクデナシ"],
      ["ARTIST", [1], "ロクデナシ"],
      ["ARTIST", [2], "ロクデナシ"],
      ["TITLE", [1], "エンドロール"],
    ],
  );
  assert.deepEqual(
    compiled.intl_edits.map((e) => [e.tag, e.track_ids, e.value]).sort(),
    [
      ["ALBUM", [1, 2], "Frozen Flower"],
      ["ALBUMARTIST", [1, 2], "Rokudenashi"],
      ["ARTIST", [1], "Rokudenashi"],
      ["ARTIST", [2], "Rokudenashi"],
      ["TITLE", [1], "End Roll"],
    ],
  );
  // No stale original/source attached when primary was replaced simultaneously.
  for (const ie of compiled.intl_edits) {
    assert.equal(ie.original, undefined);
    assert.equal(ie.source, undefined);
  }
});

test("projectExportName mirrors all export profile intl_titles modes", () => {
  assert.deepEqual(projectExportName("エンドロール", "End Roll", "intl_keep"), {
    main: "End Roll",
    original: "エンドロール",
    intl: "",
  });
  assert.deepEqual(projectExportName("エンドロール", "End Roll", "intl_both"), {
    main: "End Roll",
    original: "エンドロール",
    intl: "End Roll",
  });
  assert.deepEqual(projectExportName("エンドロール", "End Roll", "keep"), {
    main: "エンドロール",
    original: "",
    intl: "End Roll",
  });
  assert.deepEqual(projectExportName("エンドロール", "End Roll", "compose", "{original} ({international})"), {
    main: "エンドロール (End Roll)",
    original: "",
    intl: "",
  });
  assert.deepEqual(projectExportName("エンドロール", "End Roll", "off"), {
    main: "エンドロール",
    original: "",
    intl: "",
  });
});

test("paired non-Latin review rows are not counted as pending warnings in Summary", () => {
  const base = {
    ...ctx,
    schema: { ...schema, required: ["ALBUM", "TITLE"] },
    tags: {
      1: { ALBUM: ["すずめの戸締まり"], TITLE: ["すずめの涙"] },
      2: { ALBUM: ["すずめの戸締まり"], TITLE: ["カナタハルカ"] },
    },
  };
  const remote = {
    ...online(),
    differs: [
      { ...field, severity: "info", tag: "ALBUM", track_ids: [1, 2], current: ["すずめの戸締まり"], value: "Suzume", ticked: false, name_class: "review" },
      { ...field, severity: "info", tag: "TITLE", track_ids: [1], current: ["すずめの涙"], value: "Tears of Suzume", ticked: false, name_class: "review" },
      { ...field, severity: "warn", tag: "TITLE", track_ids: [2], current: ["カナタハルカ"], value: "Kanata Haluka (Alt)", ticked: false, name_class: "warning", alignment: "duration_conflict" },
    ],
  };
  const rows = withNameEditors(base, tracks, propose(base, tracks, remote));
  const variants = new Map(rows.filter((p) => p.intl).map((p) => [`${p.intl.tag}:${p.ids.join(",")}`, p]));
  const choices = applyNameMode("pair", {}, false, rows, {});

  const album = rows.find((p) => p.tag === "ALBUM");
  const pairedTrack = rows.find((p) => p.tag === "TITLE" && p.ids[0] === 1);
  const warnTrack = rows.find((p) => p.tag === "TITLE" && p.ids[0] === 2);

  // Paired review rows already hold the edition title in *_INTL -> not pending!
  assert.deepEqual(isPendingNameProposal(album, variants.get("ALBUM:1,2"), choices, {}), {
    pendingWarn: false,
    pendingReview: false,
  });
  assert.deepEqual(isPendingNameProposal(pairedTrack, variants.get("TITLE:1"), choices, {}), {
    pendingWarn: false,
    pendingReview: false,
  });
  // Unconfirmed duration warning stays pending until user explicitly decides.
  assert.deepEqual(isPendingNameProposal(warnTrack, variants.get("TITLE:2"), choices, {}), {
    pendingWarn: true,
    pendingReview: false,
  });
});

test("a saved solo confirmation yields to a selected edition but protects explicit credit changes", () => {
  const credit = {
    tag: "ALBUMARTIST", index: 0, original: "Rokudenashi", names: ["Rokudenashi"],
    joins: [], international: [""], track_ids: [1, 2],
  };
  const base = { ...credit, parts: credit.names };
  const offer = {
    key: "artist", scope: "artist", tag: credit.tag, ids: [1, 2], replace: true, selected: true,
    value: "ロクデナシ", online: { source: "musicbrainz", release },
  };
  const keep = (edits, source = base, proposals = [offer]) => creditOverrides(edits, [source], proposals, {});
  assert.deepEqual(keep([credit]), []);
  assert.deepEqual(keep([credit], base, [{ ...offer, selected: false }]), [credit]);
  for (const change of [{ names: ["Another artist"] }, { international: ["My translation"] }, { replace_plural: true }]) {
    const edits = [{ ...credit, ...change }];
    assert.deepEqual(keep(edits), edits);
  }
  for (const change of [{ ambiguous: true }, { plural_conflict: true }, { parts: ["A", " & ", "B"] },
    { international: ["Stored translation"] }]) {
    assert.deepEqual(keep([credit], { ...base, ...change }), [credit]);
  }
  const mixed = [{ ...credit, track_ids: [1] }, { ...credit, track_ids: [2], names: ["Manual"] }];
  assert.deepEqual(keep(mixed), mixed);
});

test("pair solo roles only on the same track and never replace explicit or ambiguous credits", () => {
  const name = "宇宙コンビニ", value = "Uchu-Conbini";
  const ctx = { schema: { required: ["ARTIST"], recommended: ["ALBUMARTIST"] },
    tags: { 1: { ARTIST: [name], ALBUMARTIST: [name] }, 2: { ARTIST: [name], ALBUMARTIST: [name] } } };
  const credit = { index: 0, original: name, names: [name], joins: [], parts: [name], international: [""], track_ids: [1, 2] };
  const album = { ...credit, tag: "ALBUMARTIST" };
  const track = { ...credit, tag: "ARTIST" };
  const offer = { key: "album", tag: "ALBUMARTIST_INTL", intl: { tag: album.tag, candidates: [], recommended: null },
    scope: "artist", ids: [1, 2], value, selected: true };
  const pair = (target = track, options = {}) => pairSoloCredits(options.ctx ?? ctx, [album, target],
    options.edits ?? [], options.offers ?? [offer], options.choices ?? {});
  assert.deepEqual(pair(), [{tag: "ARTIST", track_ids: [1, 2], value}]);
  assert.deepEqual(pair(track, { offers: [{...offer, ids: [1]}] }), [{tag: "ARTIST", track_ids: [1], value}]);
  assert.deepEqual(pair(track, { offers: [{...offer, intl: {...offer.intl, tag: track.tag}, tag: "ARTIST_INTL"}] }),
    [{tag: "ALBUMARTIST", track_ids: [1, 2], value}]);
  assert.deepEqual(pair(track, { ctx: {...ctx, removed: {1: ["ARTIST_INTL"]}} }), [{tag: "ARTIST", track_ids: [2], value}]);
  for (const change of [{ ambiguous: true }, { plural_conflict: true }, { international: ["My spelling"] },
    { names: [name, "Guest"], joins: [" & "] }, { original: "Guest", names: ["Guest"] }]) {
    assert.deepEqual(pair({...track, ...change}), []);
  }
  assert.deepEqual(pair(track, {edits: [{...track, international: ["Manual"]}]}), []);
  assert.deepEqual(pair(track, {choices: {album: {manual: true, checked: false, value}}}), []);
  assert.deepEqual(pair(track, {offers: [offer, {...offer, key: "other", tag: "ARTIST_INTL",
    intl: {...offer.intl, tag: "ARTIST"}, ids: [1], value: "Conflicting spelling"}]}), []);
  assert.deepEqual(pair(track, {offers: [offer, {key:"warn",tag:"ARTIST",scope:"artist",ids:[1,2],online:{name_class:"warning"}}]}), []);
});

test("an explicit empty edition hint enables manual entry without a default edit", () => {
  const rows = propose({ ...ctx, edition_hint: null }, tracks);
  const edition = rows.find(row => row.tag === "EDITION");
  assert.equal(edition.value, "");
  assert.equal(edition.selected, false);
  assert.deepEqual(compile(rows, {}), compile(propose(ctx, tracks), {}));
});

test("release flags require confirmation and permit a manual edition instead", () => {
  const hint = { ids: [1,2], value: "Deluxe Edition", editable: true, sources: { QOBUZ_ALBUM_RELEASE_TAGS: ["deluxe"] } };
  const rows = propose({ ...ctx, publication: { EDITION: hint }, edition_hint: null }, tracks);
  const edition = rows.find(row => row.tag === "EDITION");
  assert.equal(edition.selected, false);
  assert.match(edition.alias, /QOBUZ_ALBUM_RELEASE_TAGS/);
  assert.equal(compile([edition], {}).local_edits.length, 0);
  const selected = { ...selection(edition, {}), checked: true };
  assert.equal(compile([edition], { [edition.key]: selected }).local_edits[0].source, "alias");
  const manual = { ...selected, value: "Japanese Edition", manual: true };
  assert.equal(compile([edition], { [edition.key]: manual }).local_edits[0].source, "manual");
});
