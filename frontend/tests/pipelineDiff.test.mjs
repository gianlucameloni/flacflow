import { test } from "node:test";
import assert from "node:assert/strict";
import { groupDiff, totals } from "../src/components/pipelineDiff.ts";

const tag = { kind:"changed", old_key:"artist", key:"ARTIST", old:["A ; B"], new:["A","B"] };
const track = (id, patch={}, pictures=null)=>({track_id:id,tags:[{...tag,...patch}],pictures});
const album = (tracks)=>({tracks,provider_id:2,assigned_provider_id:2});

test("groups are exact, including spelling, list boundaries, order and empty slots",()=>{
  const plan=album([
    track(1),track(2),track(3,{old_key:"ARTIST"}),track(4,{new:["B","A"]}),
    track(5,{new:["A ; B"]}),track(6,{new:["A","","B"]}),
    track(7,{kind:"added",old_key:null,old:[]}),track(8,{kind:"removed",new:[]}),
  ]);
  const {groups,counts}=groupDiff(plan);
  assert.deepEqual(counts,{all:7,added:1,changed:5,removed:1,pictures:0});
  assert.deepEqual(groups[0].tracks.map(t=>t.track_id),[1,2]);
  assert.deepEqual(totals([plan]),{tags:8,pictures:0,profiles:0});
});

test("picture groups preserve hash, role and order even at equal counts",()=>{
  const a={hash:"a",type:3}, b={hash:"b",type:3};
  const image = (id,after)=>track(id,{}, {before:[a],after});
  const plan=album([image(1,[b]),image(2,[b]),image(3,[{...a,type:4}]),image(4,[a,b]),image(5,[b,a])]);
  assert.equal(groupDiff(plan).counts.pictures,4);
  assert.deepEqual(totals([plan]),{tags:5,pictures:5,profiles:0});
});

test("totals include assignments for unchanged albums and all targets across album scopes",()=>{
  const plan=album([track(1),track(2)]);
  const empty={...album([]),provider_id:null};
  assert.equal(groupDiff(empty).counts.all,0);
  assert.deepEqual(totals([plan,album([track(3)]),empty]),{tags:3,pictures:0,profiles:1});
});
